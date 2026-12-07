# แผนพัฒนาต่อ: รองรับ Xiaomi Mi Box 4 / Android TV (`v0.2.0`)

> **สถานะ (`v0.2.0`):** พัฒนาโค้ดครบทั้ง 6 ส่วนและผ่านการตรวจสอบด้วย Unit Tests + Build + `aapt2` แล้ว — รอทดสอบบนเครื่อง Mi Box 4 จริงตามเกณฑ์ด้านล่าง

เอกสารนี้เป็นแผนต่อยอดจาก `v0.1.0` เพื่อให้แอป **HomeStream** (`io.homestream.app`) ใช้งานบน **Xiaomi Mi Box 4 / Mi Box S (Android TV)** ได้สะดวกด้วยรีโมตทีวีอย่างเดียว โดยยังคงแนวคิด **ธีม VLC (Dark + `#FF8800`) ใช้ง่ายไม่ซับซ้อน**

---

## หลักการออกแบบ: Single Universal APK

- ใช้ **APK เดียวกัน** (`io.homestream.app`, `minSdk = 26`) สำหรับทั้งมือถือ Android และ Mi Box 4 (Android TV 8.1 / 9 / 11)
- ใช้ **Release Keystore ชุดเดียวกัน** เพื่อให้อัปเดตอัตโนมัติผ่าน GitHub Releases (`.apk` + `.sha256`) ได้เหมือนกันทั้งบนมือถือและบนทีวี
- ตรวจจับโหมดทีวีอัตโนมัติขณะรันผ่าน helper `TvMode.isTv(context)`:
  - `UiModeManager.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION` หรือ
  - `packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)`

---

## งานที่ต้องทำ (6 ส่วน)

### 1. Manifest และไอคอนหน้า Home ของ Android TV
ไฟล์ที่เกี่ยวข้อง: [AndroidManifest.xml](file:///home/antigravity/thanadet2536-code/movie-home-mobile/android/app/src/main/AndroidManifest.xml), `res/drawable/tv_banner.xml`

- เพิ่ม `<category android:name="android.intent.category.LEANBACK_LAUNCHER" />` ใน `intent-filter` ของ `MainActivity` เพื่อให้ไอคอน HomeStream แสดงบนหน้า Launcher ของ Mi Box 4 ทันทีหลังติดตั้ง
- ประกาศ feature แบบไม่บังคับ (เพื่อให้ลงได้ทั้งมือถือและทีวี):
  - `<uses-feature android:name="android.hardware.touchscreen" android:required="false" />`
  - `<uses-feature android:name="android.software.leanback" android:required="false" />`
- เพิ่ม `android:banner="@drawable/tv_banner"` ขนาดมาตรฐาน `320×180dp` สไตล์ VLC Dark + กรวยส้ม `#FF8800`
- เพิ่ม permission `ACCESS_WIFI_STATE` และ `CHANGE_WIFI_MULTICAST_STATE` สำหรับเปิด `MulticastLock` ชั่วคราวระหว่างสแกนหา PC

### 2. หน้าตา 10-Foot UI และ D-pad Focus สำหรับรีโมตทีวี
ไฟล์ที่เกี่ยวข้อง: `MainActivity.kt`, [activity_main.xml](file:///home/antigravity/thanadet2536-code/movie-home-mobile/android/app/src/main/res/layout/activity_main.xml), `MediaAdapter.kt`, `ContinueWatchingAdapter.kt`

- สร้าง focus selector ขอบส้ม VLC (`#FF8800` หนา `3dp` + ขยายเบา ๆ ตอนโฟกัส) ให้เห็นชัดเจนจากระยะโซฟา 2–3 เมตร บนทุกปุ่มและการ์ด
- ในโหมด TV ปรับหน้าหลักให้เหมาะกับจอทีวีแนวนอน:
  - เปลี่ยนจาก Bottom Navigation เป็น **แถบเมนูด้านซ้าย (Left Navigation Rail)** (`วิดีโอ` / `เพลง` / `ทั้งหมด` / `ค้นหา` / `เชื่อม PC` / `อัปเดต`)
  - รายการสื่อใช้ **Grid 2–3 คอลัมน์ (`GridLayoutManager`)** พร้อมระยะปลอดภัยจากขอบจอทีวี (overscan padding `28dp` ซ้าย-ขวา / `20dp` บน-ล่าง) และตัวหนังสือขนาด `18–20sp`
  - ตั้งค่า `nextFocusRight` / `nextFocusLeft` ให้เลื่อนโฟกัสระหว่างแถบเมนูกับการ์ดหนังได้ลื่นไหล
  - **Auto-focus** การ์ด **"ดูต่อ"** หรือรายการแรกทันทีที่โหลดลิสต์เสร็จ (เปิดแอปแล้วกดปุ่ม **OK** ทีเดียวเล่นต่อได้เลย)

### 3. ควบคุมการเล่นหนังด้วยรีโมต Mi Box 4
ไฟล์ที่เกี่ยวข้อง: [PlayerActivity.kt](file:///home/antigravity/thanadet2536-code/movie-home-mobile/android/app/src/main/java/io/homestream/app/player/PlayerActivity.kt), [vlc_player_controls.xml](file:///home/antigravity/thanadet2536-code/movie-home-mobile/android/app/src/main/res/layout/vlc_player_controls.xml)

- เพิ่มการจับปุ่มรีโมต (`onKeyDown` / `dispatchKeyEvent`) ใน `PlayerActivity`:
  - **ขณะซ่อนแถบควบคุม**:
    - `DPAD_CENTER` / `ENTER` / `MEDIA_PLAY_PAUSE`: เล่น / หยุดชั่วคราว
    - `DPAD_LEFT` / `DPAD_RIGHT`: กรอถอยหลัง `-10 วิ` / เดินหน้า `+10 วิ` แบบกดรัวสะสมเวลาได้ (`-10s → -20s → -30s`) พร้อมขึ้น HUD กลางจอ
    - `DPAD_UP` / `DPAD_DOWN`: เปิดแถบควบคุมและโฟกัสไปที่ปุ่มเล่น/แถบเวลา
    - `MENU` / `CAPTIONS` / กด `OK` ค้าง: เปิดหน้าต่างเลือกซับไตเติล / แทร็กเสียง / ความเร็วทันที
    - `BACK`: ซ่อนแถบควบคุมก่อน ถ้าแถบซ่อนอยู่แล้วกดอีกครั้งจึงออกจากหน้าเล่น
  - **โหมด TV**: ซ่อนปุ่มที่ไม่จำเป็นบนทีวี (`btnRotate`, `btnLock`) และกำหนดลำดับโฟกัสให้ครบทุกปุ่มบนแถบควบคุม

### 4. เชื่อมต่อ PC อัตโนมัติโดยไม่ต้องพิมพ์ IP บนรีโมต
ไฟล์ที่เกี่ยวข้อง: `LanDiscovery.kt`, `MainActivity.kt` (`ConnectPcDialog`)

- เมื่อเปิดหน้าต่างเชื่อมต่อ PC ในโหมด TV ให้เริ่มสแกน UDP พอร์ต `8766` อัตโนมัติทันที
- ขอ `WifiManager.MulticastLock` ระหว่างสแกนแล้วปล่อยคืนใน `finally` เพื่อให้กล่อง Mi Box 4 รับ broadcast packet บน Wi-Fi บ้านได้เสถียรขึ้น
- โฟกัสไปที่การ์ด PC ที่พบให้กด **OK** เชื่อมต่อได้เลย (มีช่องกรอก IP ด้วยคีย์บอร์ดทีวีเป็นทางเลือกสำรอง และจำเครื่องล่าสุดไว้ถาวร)

### 5. ซับไทยบนจอทีวี, เสียง MKV และทรัพยากรเครื่อง Mi Box 4
ไฟล์ที่เกี่ยวข้อง: `PlayerActivity.kt`, `PreferencesStore.kt`

- เพิ่มตัวเลือก **ขนาดซับไตเติล** (`เล็ก` / `ปกติ` / `ใหญ่` / `ใหญ่มาก`) บันทึกใน `PreferencesStore` โดยในโหมด TV ตั้งค่าเริ่มต้นเป็น **`ใหญ่`** เพื่อให้อ่านชัดจากโซฟา
- รองรับวิดีโอ 4K H.264 / HEVC ผ่าน Hardware MediaCodec (Amlogic) บน Mi Box 4 และเพิ่มปุ่มสลับโหมด PC FFmpeg (`&transcode=1`) ให้กดเลือกได้จากหน้าต่างแทร็กหรือหน้าจอแจ้งเตือนเมื่อเจอ MKV เสียง AC3/DTS ที่ทีวีถอดรหัสตรงไม่ได้
- คุมหน่วยความจำให้เบาเหมาะกับสเปก Mi Box 4 (RAM 2 GB) และคืน instance ของ `ExoPlayer` ทันทีใน `onStop`

### 6. การติดตั้งครั้งแรกและ Auto-Update บน Android TV
ไฟล์ที่เกี่ยวข้อง: `UpdateInstaller.kt`, [RELEASE_SETUP.md](file:///home/antigravity/thanadet2536-code/movie-home-mobile/docs/RELEASE_SETUP.md)

- ห่อการเปิดหน้าสิทธิ์ `Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES` ด้วย `try/catch (ActivityNotFoundException)` เพราะกล่อง Android TV บางเฟิร์มแวร์ไม่มีหน้านั้นตรง ๆ โดยให้แสดงข้อความภาษาไทยแนะนำทางเข้าแทน (`การตั้งค่า → แอป → ความปลอดภัยและข้อจำกัด → แหล่งที่ไม่รู้จัก`)
- เพิ่มคู่มือลง APK ครั้งแรกบน Mi Box 4 (USB Flash Drive + File Manager / แอป Send Files to TV / `adb install`) ส่วนเวอร์ชันถัดไปจะอัปเดตจาก GitHub Releases ในตัวแอปได้อัตโนมัติ

---

## เกณฑ์ผ่าน (Acceptance Checklist สำหรับ `v0.2.0`)

- [ ] ติดตั้งบน Mi Box 4 แล้วเห็นแบนเนอร์ **HomeStream** บนหน้า Android TV Home Launcher
- [ ] ใช้งานทุกหน้าได้ครบด้วยรีโมต Mi Box 4 100% (D-pad + OK + Back) โดยไม่ต้องต่อเมาส์
- [ ] เปิดแอปครั้งแรกค้นหา PC ในบ้านเจอและกดเชื่อมได้โดยไม่ต้องพิมพ์ IP
- [ ] กรอหนัง `-10 / +10 วิ` ด้วยปุ่มซ้าย/ขวาบนรีโมต หยุด/เล่น และเปลี่ยนซับไตเติลได้ทันที
- [ ] ซับไทยขนาดใหญ่อ่านชัดเต็มตาบนจอทีวี และเล่นไฟล์ MKV/HEVC + เพลงต่อเนื่องได้ราบรื่น
- [ ] อัปเดตเวอร์ชันใหม่ผ่าน GitHub Releases จากหน้าจอทีวีได้จริง
