# แผนการสร้าง movie-home-mobile

ผู้ใช้คนเดียว ใช้ในบ้านเท่านั้น PC กับมือถืออยู่ Wi-Fi เดียวกัน ไม่เปิดออกอินเทอร์เน็ต

## 1. เป้าหมาย
- PC: โปรแกรมหน้าต่าง เปิดมาเลือกโฟลเดอร์หนัง/วิดีโอ/เพลงได้เลย จำโฟลเดอร์ไว้ กดเริ่ม/หยุดแชร์ โชว์ IP:port ให้ใส่ในแอปมือถือ
- มือถือ: แอป APK เปิดแล้วเห็นลิสต์หนัง/เพลง ค้นหาได้ เล่นเต็มจอ มีซับไตเติลขึ้น จำจุดที่ดูค้างไว้
- อัปเดตอัตโนมัติผ่าน GitHub Releases ทั้งแอปมือถือ (และ PC ถ้าทำได้)

## 2. สถาปัตยกรรม
- PC server: Python stdlib ล้วน (tkinter GUI + ThreadingHTTPServer) ไม่ต้องลง dependency
  - โค้ดต้นแบบอยู่ใน `pc/home_stream_pc.py` ใช้ต่อได้เลย
  - สแกนโฟลเดอร์ที่เลือก (recursive) ไฟล์วิดีโอ mp4/mkv/webm/mov/avi/m4v/ts เสียง mp3/flac/m4a/ogg/wav/aac
  - `GET /api/list` คืน JSON รายการ + ซับที่จับคู่ได้
  - `GET /stream?path=` สตรีมพร้อม Range request (เลื่อนเวลาได้) กัน path นอกโฟลเดอร์ที่เลือก (404)
  - `GET /subtitle?path=` แปลง .srt เป็น WebVTT สด รองรับ encoding utf-8-sig/cp874
  - จับคู่ซับ: ชื่อเดียวกับหนัง (.srt/.vtt) และแบบ movie.th.srt / movie.en.srt
  - พอร์ต 8765, bind 0.0.0.0, โชว์ LAN IP ในหน้าต่างโปรแกรม
- มือถือ: Android Kotlin แอปเดียว
  - โค้ดต้นแบบอยู่ใน `android/` (WebView โหลดหน้า player จาก PC, จำ IP, กดค้างเปลี่ยน IP, เต็มจอวิดีโอ)
  - หน้า player อยู่ที่ `pc/player.html` (ค้นหา, แยกวิดีโอ/เพลง, track ซับ, จำตำแหน่งด้วย localStorage, เล่นไฟล์ถัดไปอัตโนมัติ)
  - ทางเลือกยกระดับ: เปลี่ยนตัวเล่นเป็น Media3/ExoPlayer ถ้า WebView เล่น MKV/HEVC ไม่ได้ (ดูข้อ 6)

## 3. งานที่ต้องทำ (เรียงลำดับ)
1. PC: ทดสอบ GUI บน Windows จริง เลือกโฟลเดอร์ เริ่มแชร์ มือถือเปิดลิงก์ได้ (Windows Firewall กด Allow เฉพาะ Private network)
2. Android: build APK จาก `android/` ด้วย GitHub Actions (workflow มีแล้วที่ `.github/workflows/build-apk.yml`) ติดตั้งบนมือถือจริง เชื่อม IP ของ PC ดูหนัง+ซับได้
3. ทดสอบไฟล์จริงหลายแบบ: MP4, MKV, เพลง MP3/FLAC, ซับไทย .srt (cp874) และ .vtt
4. เก็บงาน UX: ปุ่มใหญ่ ตัวหนังสือไทยอ่านง่าย หน้าจอเดียวจบ ไม่มีโฆษณา
5. อัปเดตอัตโนมัติ (ข้อ 5) แล้วปล่อย v0.1.0

## 4. ข้อจำกัดที่รู้แล้ว
- เบราว์เซอร์/WebView มือถือเล่น MP4/WebM/MP3 ได้ตรง แต่ MKV เสียง AC3 หรือภาพ HEVC อาจไม่มีเสียง/เล่นไม่ได้
- ถ้าไฟล์ส่วนใหญ่เป็น MKV ให้ทำขั้นแปลงสดด้วย ffmpeg บน PC (remux เป็น MP4 แบบ stream copy ก่อน ถ้า codec ไม่รองรับค่อย transcode) หรือเปลี่ยนตัวเล่นมือถือเป็น ExoPlayer ซึ่งรองรับ MKV/HEVC/AC3 กว้างกว่า
- ไม่ทำระบบบัญชีผู้ใช้ ไม่เปิดพอร์ตออกอินเทอร์เน็ต ความปลอดภัยอาศัยวง LAN บ้าน + กัน path traversal

## 5. อัปเดตอัตโนมัติผ่าน GitHub
- Repo: thanadet2536-code/movie-home-mobile (public)
- ปล่อยเวอร์ชันด้วย tag `vX.Y.Z` → GitHub Actions build APK เซ็น release แล้วแนบใน GitHub Releases พร้อมไฟล์ .sha256
- กุญแจเซ็นเก็บใน GitHub Secrets เท่านั้น (KEYSTORE_BASE64, KEYSTORE_PASSWORD, KEY_ALIAS, KEY_PASSWORD) ห้าม commit keystore ลง repo เด็ดขาด สร้างด้วย keytool RSA-4096 PKCS12 บนเครื่องผู้ใช้แล้วใส่ Secrets ผ่าน `gh secret set` จากไฟล์ (ดูขั้นตอนละเอียดที่ [RELEASE_SETUP.md](RELEASE_SETUP.md))
- แอปเช็ก Releases ล่าสุดทุก 12 ชม. และเมื่อเปิดแอป ถ้ามีเวอร์ชันใหม่กว่าให้แจ้งเตือน ดาวน์โหลด APK ตรวจ SHA-256 + package name + versionCode สูงกว่าเดิม + ใบรับรองเซ็นตรงกับตัวที่ติดตั้งอยู่ ก่อนเปิดตัวติดตั้ง Android
- ห้ามปล่อย debug APK ใน Releases และ workflow ต้อง fail ถ้าไม่มี keystore secret (บทเรียนจาก print-me; ตั้งค่าไว้ที่ `.github/workflows/release-apk.yml`)
- PC: เช็กเวอร์ชันจาก Releases เช่นเดียวกัน แจ้งเตือนพร้อมลิงก์ดาวน์โหลด (อัปเดตเองอัตโนมัติเป็นขั้นเสริม)

## 6. เกณฑ์ผ่าน (acceptance)
- [ ] PC เลือกโฟลเดอร์ได้ จำไว้หลังปิดเปิดใหม่ เริ่ม/หยุดแชร์ได้
- [ ] มือถือเห็นลิสต์ ค้นหาได้ เล่นหนังเต็มจอ เลื่อนเวลาได้ ซับไทยขึ้นตรงเวลา
- [ ] เพลงเล่นต่อเนื่องไฟล์ถัดไป จำจุดที่ค้างไว้
- [ ] เปิดไฟล์นอกโฟลเดอร์ที่เลือกไม่ได้
- [ ] APK เซ็น release อยู่บน GitHub Releases อัปเดตในตัวแอปได้จริงหนึ่งรอบ
