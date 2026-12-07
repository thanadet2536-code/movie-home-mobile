package io.homestream.app
import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.view.View
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout

class MainActivity : Activity() {
    private lateinit var web: WebView
    private var customView: View? = null
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.webViewClient = WebViewClient()
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowCustomView(view: View, callback: CustomViewCallback) {
                customView = view
                (window.decorView as FrameLayout).addView(view)
                web.visibility = View.GONE
            }
            override fun onHideCustomView() {
                customView?.let { (window.decorView as FrameLayout).removeView(it) }
                customView = null; web.visibility = View.VISIBLE
            }
        }
        setContentView(web)
        val prefs = getSharedPreferences("hs", MODE_PRIVATE)
        val saved = prefs.getString("server", null)
        if (saved == null) askServer(prefs) else web.loadUrl(saved)
        web.setOnLongClickListener { askServer(prefs); true }
    }
    private fun askServer(prefs: android.content.SharedPreferences) {
        val input = EditText(this)
        input.hint = "เช่น 192.168.1.10:8765"
        input.setText(prefs.getString("server", "")?.removePrefix("http://"))
        AlertDialog.Builder(this).setTitle("ที่อยู่คอมที่บ้าน")
            .setMessage("ดูเลขจากโปรแกรม HomeStream บน PC (Wi-Fi เดียวกัน) กดค้างหน้าจอเพื่อเปลี่ยนภายหลัง")
            .setView(input)
            .setPositiveButton("เชื่อมต่อ") { _, _ ->
                var v = input.text.toString().trim()
                if (!v.startsWith("http")) v = "http://$v"
                prefs.edit().putString("server", v).apply()
                web.loadUrl(v)
            }.setCancelable(false).show()
    }
    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (customView != null) web.webChromeClient?.onHideCustomView()
        else if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }
}
