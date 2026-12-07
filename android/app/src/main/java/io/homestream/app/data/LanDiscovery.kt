package io.homestream.app.data

import android.content.Context
import android.net.wifi.WifiManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException

object LanDiscovery {
    const val DISCOVERY_PORT = 8766
    const val DISCOVERY_PAYLOAD = "HOMESTREAM_DISCOVER"

    suspend fun discover(
        context: Context? = null,
        timeoutMs: Int = 1800
    ): List<DiscoveredServer> = withContext(Dispatchers.IO) {
        val found = linkedMapOf<String, DiscoveredServer>()
        val requestBytes = DISCOVERY_PAYLOAD.toByteArray(Charsets.UTF_8)

        val multicastLock = acquireMulticastLock(context)
        val socket = DatagramSocket().apply {
            broadcast = true
            soTimeout = 450
        }

        try {
            val targets = collectBroadcastAddresses()
            sendDiscoveryBurst(socket, requestBytes, targets)

            val buf = ByteArray(2048)
            val startedAt = System.currentTimeMillis()
            val deadline = startedAt + timeoutMs
            var sentRetry = false

            while (System.currentTimeMillis() < deadline) {
                val packet = DatagramPacket(buf, buf.size)
                try {
                    socket.receive(packet)
                    val senderIp = packet.address?.hostAddress ?: continue
                    val payload = String(packet.data, packet.offset, packet.length, Charsets.UTF_8)
                    val parsed = parseDiscoveryResponse(payload, senderIp) ?: continue
                    found["${parsed.ip}:${parsed.port}"] = parsed
                } catch (_: SocketTimeoutException) {
                    if (!sentRetry && found.isEmpty() && System.currentTimeMillis() - startedAt >= 420L) {
                        sentRetry = true
                        sendDiscoveryBurst(socket, requestBytes, targets)
                    }
                } catch (_: Exception) {
                    break
                }
            }
        } finally {
            socket.close()
            releaseMulticastLock(multicastLock)
        }

        found.values.sortedBy { it.name.lowercase() }
    }

    private fun sendDiscoveryBurst(
        socket: DatagramSocket,
        requestBytes: ByteArray,
        targets: List<InetAddress>
    ) {
        for (target in targets) {
            try {
                val packet = DatagramPacket(requestBytes, requestBytes.size, target, DISCOVERY_PORT)
                socket.send(packet)
            } catch (_: Exception) {
                // Best effort across interfaces
            }
        }
    }

    private fun acquireMulticastLock(context: Context?): WifiManager.MulticastLock? {
        if (context == null) return null
        return try {
            val wifiManager = context.applicationContext
                .getSystemService(Context.WIFI_SERVICE) as? WifiManager ?: return null
            wifiManager.createMulticastLock("homestream_lan_discover").apply {
                setReferenceCounted(false)
                acquire()
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun releaseMulticastLock(lock: WifiManager.MulticastLock?) {
        if (lock == null) return
        try {
            if (lock.isHeld) {
                lock.release()
            }
        } catch (_: Exception) {
        }
    }

    fun parseDiscoveryResponse(jsonString: String, senderIp: String): DiscoveredServer? {
        return try {
            val obj = JSONObject(jsonString.trim())
            val service = obj.optString("service", "")
            if (service.isNotEmpty() && !service.equals("homestream", ignoreCase = true)) {
                return null
            }
            val port = obj.optInt("port", ServerClient.DEFAULT_PORT)
                .takeIf { it in 1..65535 } ?: ServerClient.DEFAULT_PORT
            val name = obj.optString("name", "").ifBlank { senderIp }
            val version = obj.optString("version", "")
            val cleanIp = senderIp.substringBefore('%')
            val formattedIp = if (cleanIp.contains(":") && !cleanIp.startsWith("[")) "[$cleanIp]" else cleanIp
            DiscoveredServer(
                name = name,
                ip = cleanIp,
                port = port,
                version = version,
                baseUrl = "http://$formattedIp:$port"
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun collectBroadcastAddresses(): List<InetAddress> {
        val addresses = linkedSetOf<InetAddress>()
        try {
            addresses.add(InetAddress.getByName("255.255.255.255"))
        } catch (_: Exception) {
        }
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return addresses.toList()
            while (interfaces.hasMoreElements()) {
                val iface = interfaces.nextElement()
                if (!iface.isUp || iface.isLoopback) continue
                for (ifaceAddr in iface.interfaceAddresses) {
                    val broadcast = ifaceAddr.broadcast ?: continue
                    if (ifaceAddr.address is Inet4Address) {
                        addresses.add(broadcast)
                    }
                }
            }
        } catch (_: Exception) {
        }
        return addresses.toList()
    }
}
