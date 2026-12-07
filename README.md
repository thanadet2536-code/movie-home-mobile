# HomeStream (`movie-home-mobile`)

โปรแกรมสตรีมหนัง วิดีโอ และเพลงภายในบ้านสำหรับผู้ใช้คนเดียว — เปิดแชร์โฟลเดอร์จาก **PC (Windows)** แล้วดูบน **Android** ผ่าน Wi-Fi บ้านเดียวกันในธีม **VLC (Dark + Cone Orange `#FF8800`)** เรียบง่าย ไม่มีโฆษณา ไม่ต้องสมัครสมาชิก และไม่เปิดพอร์ตออกอินเทอร์เน็ต

---

## จุดเด่นหลัก

- **PC Server แบบไม่ต้องลงไลบรารีเสริม (`pc/`)**
  - เขียนด้วย Python 3 stdlib ล้วน (Tkinter GUI + `ThreadingHTTPServer`)
  - จำรายชื่อโฟลเดอร์ที่เลือกไว้ใน `pc/folders.json` และกันการเข้าถึงไฟล์นอกโฟลเดอร์ที่อนุญาต (strict path validation)
  - รองรับทั้งโหมดหน้าต่าง GUI และ `--headless`
- **แอป Android Native ด้วย Media3 ExoPlayer (`android/`, package `io.homestream.app`)**
  - เล่นไฟล์ **วิดีโอ** (`MP4`, `MKV/HEVC`, `WebM`, `MOV`, `AVI`, `M4V`, `TS`) และ **เพลง** (`MP3`, `FLAC`, `M4A`, `OGG`, `WAV`, `AAC`) พร้อมตัวเลือก fallback transcode ผ่าน `ffmpeg` บน PC (ถ้ามีติดตั้ง)
  - รองรับซับไตเติล `.srt` / `.vtt` ทั้งภาษาไทย (`cp874`, `utf-8-sig`, `utf-16`) และอังกฤษ แปลงเป็น WebVTT สดอัตโนมัติ รวมถึงเลือกแทร็กซับ/เสียงที่ฝังใน MKV และปรับความเร็ว (`0.75x`–`2.0x`)
  - **ค้นหาคอมในบ้านอัตโนมัติ** ผ่าน UDP Broadcast พอร์ต **`8766`** (`HOMESTREAM_DISCOVER`) และสตรีมผ่าน HTTP พอร์ต **`8765`** (หรือกรอก IP เองได้)
  - **ฟังเพลงพื้นหลัง + Mini Player Bar** ผ่าน Media3 `MediaSessionService` เล่นต่อเนื่องเพลงถัดไปแม้ล็อกหน้าจอ
  - **ดูต่อ (Continue Watching)** จำจุดที่ดู/ฟังค้างไว้ในเครื่อง
- **อัปเดตอัตโนมัติผ่าน Signed GitHub Releases**
  - แอปมือถือเช็ก Releases ล่าสุดจาก `thanadet2536-code/movie-home-mobile` ทุก 12 ชม. และตอนเปิดแอป พร้อมตรวจ **SHA-256 + package name (`io.homestream.app`) + `versionCode` ที่สูงกว่า + ใบรับรองเซ็นตรงกัน** ก่อนติดตั้ง
  - ฝั่ง PC แจ้งเตือนในหน้าต่างโปรแกรมเมื่อมีเวอร์ชันใหม่บน GitHub Releases

---

## เริ่มใช้งานด่วน (Quick Start)

### 1. ฝั่งคอมพิวเตอร์ (Windows PC)

1. ติดตั้ง **Python 3** (แนะนำ 3.12+) จาก [python.org](https://www.python.org/downloads/) — **ติ๊ก `Add python.exe to PATH`** ตอนติดตั้ง
2. ดาวน์โหลด `movie-home-pc-vX.Y.Z.zip` จาก [GitHub Releases](https://github.com/thanadet2536-code/movie-home-mobile/releases) แล้วแตกไฟล์ (หรือใช้โฟลเดอร์ `pc/` จาก repo นี้)
3. ดับเบิลคลิก **`pc/start_windows.bat`** (หรือรัน `python pc/home_stream_pc.py`)
4. กดเลือกโฟลเดอร์หนัง/เพลง แล้วกด **เริ่มแชร์ไปมือถือ**
   - หาก Windows Defender Firewall เด้งถาม ให้เลือกอนุญาตเฉพาะ **Private networks** (Wi-Fi บ้าน)
   - ตัวอย่างการรันแบบไม่มีหน้าต่าง (CLI):
     ```bash
     python pc/home_stream_pc.py --headless --folder "D:\Movies" --port 8765
     ```

### 2. ฝั่งมือถือ Android และกล่อง Xiaomi Mi Box 4 (`API 26+`)

ใช้ไฟล์ **`movie-home-mobile-vX.Y.Z.apk`** ตัวเดียวกัน (Universal Signed Release APK) ทั้งบนมือถือและ Android TV จาก [GitHub Releases](https://github.com/thanadet2536-code/movie-home-mobile/releases):
> หมายเหตุ: หากใช้ Debug APK จาก GitHub Actions Artifact เพื่อทดสอบชั่วคราว จะไม่สามารถอัปเดตทับด้วย Signed Release APK ได้โดยตรง ต้องถอนการติดตั้งตัว Debug ออกก่อน

- **บนมือถือ Android**: ติดตั้ง APK, เชื่อมต่อ Wi-Fi บ้านเดียวกับ PC แล้วกด **"ค้นหาคอมในบ้านอัตโนมัติ"** (หรือกรอก `IP:8765`)
- **บน Xiaomi Mi Box 4 / Android TV**:
  1. นำไฟล์ APK ลงกล่องด้วยวิธีใดวิธีหนึ่ง:
     - คัดลอกใส่ **USB Flash Drive** เสียบเข้าพอร์ต USB ของ Mi Box 4 แล้วเปิดติดตั้งผ่านตัวจัดการไฟล์ (เปิดอนุญาต *แหล่งที่ไม่รู้จัก* ใน `การตั้งค่า → แอป → ความปลอดภัยและข้อจำกัด`)
     - ส่งไฟล์ผ่าน Wi-Fi ด้วยแอป **Send Files to TV** จาก Play Store
     - หรือผ่าน ADB: `adb connect <TV_IP>:5555 && adb install movie-home-mobile-vX.Y.Z.apk`
  2. แอปจะแสดงบนหน้า Home ของ Android TV อัตโนมัติ พร้อม UI ฝั่งซ้าย + Grid สำหรับรีโมต, Auto-focus การ์ด **ดูต่อ**, และค้นหา PC อัตโนมัติ
  3. **การควบคุมด้วยรีโมตขณะดูหนัง**:
     - `OK`: เล่น / หยุดชั่วคราว (`กด OK ค้าง` หรือ `Menu`: เปิดเลือกซับ, ขนาดซับ, เสียง, ความเร็ว และสลับโหมด PC FFmpeg)
     - `ซ้าย / ขวา`: กรอ `-10 / +10 วินาที` (กดรัวเพื่อสะสมเวลาได้)
     - `ขึ้น / ลง`: เปิดแถบควบคุมและแถบเลื่อนเวลา
     - `Back`: ซ่อนแถบควบคุมก่อน แล้วกดซ้ำเพื่อออก
  4. เวอร์ชันถัดไปสามารถกด **อัปเดต** ภายในแอปบนหน้าจอทีวีได้ทันที (ใช้ใบรับรองเซ็นเดียวกัน)

---

## โครงสร้างโปรเจกต์

| โฟลเดอร์ / ไฟล์ | หน้าที่ |
|---|---|
| `pc/home_stream_pc.py` | เซิร์ฟเวอร์สตรีม HTTP (`8765`), UDP LAN Discovery (`8766`), แปลงซับ `.srt`→`.vtt`, GUI ธีม VLC |
| `pc/player.html` | หน้า Web Player สำรองในธีม VLC Dark + Orange |
| `pc/start_windows.bat` | ตัวเปิดโปรแกรมสำหรับ Windows |
| `pc/test_server.py` | Unit tests สำหรับ PC server (`unittest`) |
| `android/` | แอป Android / Android TV Kotlin + Media3 ExoPlayer + MediaSessionService + GitHub Updater |
| `.github/workflows/build-apk.yml` | CI ทดสอบ PC + Android unit tests และ build Debug APK artifact (ไม่สร้าง Release) |
| `.github/workflows/release-apk.yml` | CD ตรวจ Secrets แบบ Strict, build & verify Signed Release APK + PC zip + `.sha256` ลง GitHub Releases |

---

## สำหรับผู้พัฒนาและผู้ดูแลการปล่อยเวอร์ชัน

- แผนการออกแบบและเกณฑ์ทดสอบหลัก: [docs/PLAN.md](docs/PLAN.md)
- แผนพัฒนาต่อสำหรับ Xiaomi Mi Box 4 (`v0.2.0`): [docs/PLAN_MIBOX4.md](docs/PLAN_MIBOX4.md)
- คู่มือสร้าง Keystore, ตั้ง GitHub Secrets และปล่อยเวอร์ชัน: [docs/RELEASE_SETUP.md](docs/RELEASE_SETUP.md)

คำสั่งทดสอบในเครื่อง:

```bash
# ทดสอบ PC server
python3 -m py_compile pc/home_stream_pc.py pc/test_server.py
python3 -m unittest discover -s pc -v

# ทดสอบ Android unit tests และ build debug APK
cd android && gradle :app:testDebugUnitTest :app:assembleDebug
```
