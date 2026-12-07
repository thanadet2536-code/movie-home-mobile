# คู่มือตั้งค่า Keystore และการปล่อย Signed GitHub Release (`HomeStream`)

เอกสารนี้อธิบายขั้นตอนการสร้างกุญแจเซ็นแอป Android (Release Keystore), การตั้งค่า GitHub Secrets บน repo `thanadet2536-code/movie-home-mobile` และการปล่อยเวอร์ชันแรก (`v0.1.0`) ผ่าน `.github/workflows/release-apk.yml`

> **สำคัญมาก:** Workflow `.github/workflows/release-apk.yml` จะ **หยุดทำงานทันที (Hard-Fail)** หากยังไม่ได้ตั้งค่า GitHub Secrets ครบทั้ง 4 ตัว เพื่อป้องกันไม่ให้ปล่อย Debug APK ขึ้น GitHub Releases และเพื่อให้ระบบอัปเดตอัตโนมัติในแอป (`io.homestream.app`) ตรวจลายเซ็นผ่านทุกครั้ง

---

## 1. สิ่งที่ต้องมีบนเครื่องของคุณก่อนเริ่ม

1. **Java JDK 17 ขึ้นไป** (มีคำสั่ง `keytool` ติดมาด้วย)
2. **GitHub CLI (`gh`)** ที่ล็อกอินบัญชีเจ้าของ repo แล้ว (`gh auth login`)
3. **Git** ที่เชื่อมกับ `thanadet2536-code/movie-home-mobile`

---

## 2. สร้าง Release Keystore บนเครื่องผู้ใช้ (ห้าม commit ลง Git เด็ดขาด)

สร้างไฟล์ Keystore แบบ **PKCS12**, **RSA 4096-bit**, อายุ **10,000 วัน**, ชื่อ alias **`homestream`** โดยเก็บไว้นอกโฟลเดอร์ repo (เช่น ใน Home directory)

### บน Linux / macOS

```bash
keytool -genkeypair \
  -v \
  -keystore "$HOME/homestream-release.p12" \
  -storetype PKCS12 \
  -alias homestream \
  -keyalg RSA \
  -keysize 4096 \
  -validity 10000
```

### บน Windows (PowerShell หรือ CMD)

```powershell
keytool -genkeypair -v `
  -keystore "$HOME\homestream-release.p12" `
  -storetype PKCS12 `
  -alias homestream `
  -keyalg RSA `
  -keysize 4096 `
  -validity 10000
```

ระหว่างรัน `keytool` จะถามให้ตั้ง:
- **Keystore password** (จดไว้ให้ปลอดภัย)
- ชื่อ-นามสกุล / องค์กร / ประเทศ (ใส่สั้น ๆ เช่น `CN=HomeStream, O=Home, C=TH` แล้วกด Enter ผ่านช่องที่ไม่ใช้ได้)
- สำหรับ `-storetype PKCS12` แนะนำให้ใช้ **Key password เดียวกันกับ Keystore password**

> ⚠️ **คำเตือนเรื่องการสำรอง Keystore (`homestream-release.p12`)**
> - **ห้าม commit** ไฟล์ `.p12`, `.jks`, `.keystore`, `.pem` ลง repo เด็ดขาด (`.gitignore` กันไว้ให้แล้วแต่อย่านำเข้ามาวางในโฟลเดอร์โปรเจกต์ตั้งแต่แรก)
> - **ต้องสำรองไฟล์ `homestream-release.p12` และรหัสผ่านไว้ในที่ปลอดภัย** (เช่น Password Manager หรือ Flash Drive เข้ารหัส)
> - หากทำไฟล์ Keystore หรือรหัสผ่านหาย แล้วต้องสร้าง Keystore ใหม่ **ใบรับรอง (certificate) จะไม่ตรงกับแอปที่ติดตั้งไว้บนมือถือ** ทำให้ Android ปฏิเสธการติดตั้งทับ และระบบ Auto-Update ของ HomeStream จะบล็อกการอัปเดตอัตโนมัติ (ต้องลบแอปเดิมแล้วติดตั้งใหม่ทั้งหมด ทำให้ค่า IP ที่จำไว้และรายการ "ดูต่อ" หาย)

---

## 3. แปลง Base64 และตั้งค่า GitHub Secrets ด้วย `gh secret set`

Workflow `.github/workflows/release-apk.yml` ใช้ Secrets ทั้งหมด **4 ตัว** (ตรงตาม `docs/PLAN.md` §5):
- `KEYSTORE_BASE64`
- `KEYSTORE_PASSWORD`
- `KEY_ALIAS` (`homestream`)
- `KEY_PASSWORD`

### 3.1 บน Linux / macOS (Bash)

```bash
# 1) แปลง keystore เป็น base64 บรรทัดเดียว แล้วส่งเข้า GitHub Secret จากไฟล์ชั่วคราว
base64 -w 0 "$HOME/homestream-release.p12" > /tmp/homestream-release.b64
# หมายเหตุสำหรับ macOS: ใช้คำสั่งนี้แทนบรรทัดบน
# base64 -i "$HOME/homestream-release.p12" | tr -d '\n' > /tmp/homestream-release.b64

gh secret set KEYSTORE_BASE64 --repo thanadet2536-code/movie-home-mobile < /tmp/homestream-release.b64
rm -f /tmp/homestream-release.b64

# 2) ตั้งค่า KEY_ALIAS
printf '%s' 'homestream' | gh secret set KEY_ALIAS --repo thanadet2536-code/movie-home-mobile

# 3) ตั้งค่า KEYSTORE_PASSWORD และ KEY_PASSWORD แบบพิมพ์ซ่อนรหัสผ่าน (ไม่ติดใน shell history)
gh secret set KEYSTORE_PASSWORD --repo thanadet2536-code/movie-home-mobile
gh secret set KEY_PASSWORD --repo thanadet2536-code/movie-home-mobile
```

### 3.2 บน Windows (PowerShell)

```powershell
# 1) แปลง keystore เป็น base64 แล้วส่งเข้า GitHub Secret และลบไฟล์ชั่วคราวทันที
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\homestream-release.p12")) |
  Set-Content -NoNewline "$env:TEMP\homestream-release.b64"
Get-Content -Raw "$env:TEMP\homestream-release.b64" |
  gh secret set KEYSTORE_BASE64 --repo thanadet2536-code/movie-home-mobile
Remove-Item "$env:TEMP\homestream-release.b64"

# 2) ตั้งค่า KEY_ALIAS
gh secret set KEY_ALIAS --repo thanadet2536-code/movie-home-mobile --body "homestream"

# 3) ตั้งค่า KEYSTORE_PASSWORD และ KEY_PASSWORD (จะมีช่องให้กรอกแบบซ่อนข้อความ)
gh secret set KEYSTORE_PASSWORD --repo thanadet2536-code/movie-home-mobile
gh secret set KEY_PASSWORD --repo thanadet2536-code/movie-home-mobile
```

### 3.3 ตรวจสอบว่า Secrets ครบทั้ง 4 ตัว

```bash
gh secret list --repo thanadet2536-code/movie-home-mobile
```

ต้องเห็นครบทั้ง `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS`, `KEY_PASSWORD`

---

## 4. ปล่อย Signed GitHub Release แรก (`v0.1.0`)

เมื่อโค้ดบน `main` พร้อมและตั้ง Secrets ครบแล้ว ให้สร้าง git tag รูปแบบ `v<major>.<minor>.<patch>` แล้ว push ขึ้น GitHub:

```bash
git checkout main
git pull origin main
git tag v0.1.0
git push origin v0.1.0
```

หรือสั่งรันแบบ Manual ได้จากหน้า GitHub:
1. ไปที่แท็บ **Actions** → **Release Signed APK** → **Run workflow**
2. กรอกช่อง **tag** เป็น `v0.1.0` แล้วกด **Run workflow**

### สิ่งที่ Workflow จะตรวจสอบและสร้างให้อัตโนมัติ

1. **ตรวจ Secrets ทั้ง 4 ตัว** — ถ้าขาดแม้แต่ตัวเดียวจะ fail ทันที
2. **คำนวณเวอร์ชันอัตโนมัติ** — จาก `v0.1.0` จะได้ `versionName = 0.1.0` และ `versionCode = 100` (ตามสูตร `major * 10000 + minor * 100 + patch`)
3. **รัน Test ทั้ง PC และ Android** (`unittest` + `:app:testDebugUnitTest`)
4. **Build และเซ็น Release APK** (`isDebuggable = false`) แล้วตรวจสอบซ้ำด้วย `apksigner verify --print-certs` และ `aapt2 dump badging` (`package: name='io.homestream.app'`, `versionCode` ตรง, ไม่มี `application-debuggable`)
5. **อัปโหลดไฟล์ขึ้น GitHub Releases (`HomeStream v0.1.0`)** พร้อม SHA-256:
   - `movie-home-mobile-v0.1.0.apk`
   - `movie-home-mobile-v0.1.0.apk.sha256`
   - `movie-home-pc-v0.1.0.zip` (`home_stream_pc.py`, `player.html`, `start_windows.bat`)
   - `movie-home-pc-v0.1.0.zip.sha256`

> 💡 **การปล่อยเวอร์ชันถัดไป:** ให้เพิ่มเลข tag เช่น `v0.1.1` (`versionCode = 101`) หรือ `v0.2.0` (`versionCode = 200`) เพื่อให้เลข `versionCode` สูงกว่าเดิมเสมอ แอปบนมือถือจึงจะตรวจพบและอัปเดตผ่าน GitHub Releases ได้อัตโนมัติ
