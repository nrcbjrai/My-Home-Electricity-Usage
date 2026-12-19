# ⚡ My-Home-Electricity-Usage

ระบบเก็บข้อมูลการใช้ไฟฟ้าในบ้านจาก **Tuya Watt Meter** ผ่านวง LAN ลงฐานข้อมูล **SQLite** ทุกชั่วโมง พร้อมหน้า **Web Dashboard** ดูย้อนหลังได้ทั้ง **รายวัน / รายสัปดาห์ / รายเดือน / รายปี / กำหนดช่วงวัน-เวลาเอง** รองรับมิเตอร์ **2 Channel** (เช่น Home + EV Charger) และคำนวณค่าไฟทั้งแบบ **Flat Rate** และ **TOU (ตามวันและช่วงเวลา)**

ออกแบบมาให้เบาและประหยัด RAM สำหรับรัน 24 ชม. บน **Raspberry Pi 3B+**

---

## 1. วิธีดึง `Device ID` และ `Local Key` ของ Tuya Watt Meter

ทำแค่ **ครั้งเดียว** หลังจากได้ Key แล้วระบบจะคุยกับมิเตอร์ตรงผ่าน LAN (เช่น `192.168.1.100`) ไม่ต้องพึ่ง Cloud อีก:

1. สมัครและเข้าสู่ระบบที่ [Tuya IoT Platform](https://iot.tuya.com/) (ฟรี)
2. ไปที่ **Cloud → Development → Create Cloud Project**
   - ตั้งชื่อโปรเจกต์ (เช่น `MyHomeMeter`)
   - เลือก **Data Center** ให้ตรงกับบัญชี SmartLife (ประเทศไทยปกติคือ **Western America** หรือ **Central Europe** — ถ้าไม่แน่ใจดูได้ในแอป SmartLife)
   - กด Authorize API: **IoT Core**, **Authorization Token Management**, **Device Status Notification**
3. ในโปรเจกต์ที่สร้าง ไปที่แท็บ **Devices → Link Tuya App Account → Add App Account**
   - เปิดแอป **SmartLife** บนมือถือ → กดสแกน QR Code เพื่อเชื่อมอุปกรณ์เข้ามา
   - จะเห็นชื่อ Tuya Watt Meter ของเราและ **Device ID**
4. ไปที่แท็บ **Overview** คัดลอก **Access ID/Client ID** และ **Access Secret/Client Secret**
5. รันคำสั่งนี้ใน Terminal (บน Windows หรือ Raspberry Pi ที่มี `tinytuya`):
   ```bash
   python -m tinytuya wizard
   ```
   - ใส่ API Key (Access ID), API Secret และ Region
   - โปรแกรมจะดึง **Device ID**, **Local Key**, และ **Protocol Version (เช่น 3.3 / 3.4 / 3.5)** ของมิเตอร์ออกมาให้ครบ
6. นำค่าที่ได้ไปกรอกในหน้า **ตั้งค่า (Settings)** ของ Dashboard แล้วกด **ทดสอบการเชื่อมต่อ & ดู Raw DPS**

---

## 2. ทดลองรันบน Windows (หรือเครื่องปัจจุบัน)

```powershell
cd My-Home-Electricity-Usage
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

เปิดเบราว์เซอร์ไปที่ `http://localhost:8085`
- ยังไม่มี Local Key ก็ลองได้ทันที: เข้าหน้า **ตั้งค่า → สร้างข้อมูลจำลอง 1 ปี (Demo)** เพื่อทดสอบกราฟรายวัน/สัปดาห์/เดือน/ปี และการสลับ Flat Rate / TOU

---

## 3. ติดตั้งบน Raspberry Pi 3B+ (รันอัตโนมัติเมื่อเปิดเครื่อง)

1. คัดลอกโฟลเดอร์ `My-Home-Electricity-Usage` ไปไว้บน Raspberry Pi (เช่น `/home/pi/My-Home-Electricity-Usage`)
2. รันสคริปต์ติดตั้ง:
   ```bash
   cd ~/My-Home-Electricity-Usage
   chmod +x deploy/install_rpi.sh
   ./deploy/install_rpi.sh
   ```
3. ตรวจสอบสถานะการทำงาน:
   ```bash
   sudo systemctl status my-home-electricity
   ```
4. เปิดดู Dashboard จากมือถือหรือคอมในบ้านผ่าน `http://<IP-ของ-Raspberry-Pi>:8085`

---

## ฟีเจอร์หลัก
- **SQLite (`data/electricity.db`)**: ไฟล์เดียวเบาๆ เปิดโหมด WAL mode ปลอดภัยต่อการเขียนและสำรองข้อมูลได้จากปุ่มในหน้าเว็บ
- **Hourly Auto-Sync**: ตั้งเวลาดึงค่าจากมิเตอร์ทุกต้นชั่วโมง (`:00`) หรือปรับรอบเวลาเองได้
- **Dashboard ครบ 4 ช่วงเวลา**: รายวัน (รายชั่วโมง), รายสัปดาห์, รายเดือน, รายปี พร้อม Export CSV
- **ตั้งค่าค่าไฟยืดหยุ่น**:
  - **Flat Rate**: ค่าเริ่มต้น `5.00` บาท/หน่วย ปรับแก้ได้ตลอด
  - **TOU**: กำหนดเรต On-Peak / Off-Peak, ช่วงเวลา (เช่น 09:00–22:00), วันที่คิด On-Peak (เช่น จ.–ศ.), วันหยุดนักขัตฤกษ์, และค่า Ft / VAT เพิ่มเติมได้
