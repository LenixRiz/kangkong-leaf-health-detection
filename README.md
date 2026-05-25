# Bitleaf CV API — Panduan Deploy ke Render

## Struktur File

```
bitleaf-api/
├── app.py            ← Flask API utama
├── requirements.txt  ← Dependensi Python
├── render.yaml       ← Konfigurasi otomatis Render
└── README.md
```

---

## Langkah Deploy

### 1. Siapkan Repository GitHub

Buat repository baru di GitHub, lalu upload ketiga file ini:
```
app.py
requirements.txt
render.yaml
```

### 2. Buat Web Service di Render

1. Buka https://render.com → **New** → **Web Service**
2. Hubungkan ke repository GitHub yang baru dibuat
3. Render akan otomatis mendeteksi `render.yaml`
4. Klik **Create Web Service**

### 3. Set Environment Variable (WAJIB)

Di Render dashboard → tab **Environment** → tambahkan:

| Key | Value |
|-----|-------|
| `FIREBASE_CREDENTIALS` | Isi dengan **seluruh konten JSON** file `serviceaccount.json` (bukan path file) |
| `FIREBASE_DATABASE_URL` | `https://skripsi-bitleaf-default-rtdb.asia-southeast1.firebasedatabase.app/` |

**Cara mendapatkan konten JSON serviceaccount:**
Buka file `serviceaccount.json`, lalu copy semua isinya (mulai `{` sampai `}`).
Paste langsung sebagai nilai environment variable.

### 4. Verifikasi Deploy

Setelah deploy selesai (±3 menit), buka:
```
https://<nama-service>.onrender.com/health
```
Harus muncul:
```json
{"status": "ok", "service": "bitleaf-cv-api"}
```

---

## Cara Pakai dari Flutter

```dart
// Saat user submit foto, panggil endpoint ini
final response = await http.post(
  Uri.parse('https://<nama-service>.onrender.com/analyze'),
  headers: {'Content-Type': 'application/json'},
  body: jsonEncode({
    'image_url':  cloudinaryUrl,   // URL foto dari Cloudinary
    'upload_key': firebaseKey,     // Key node uploads/<key> di Firebase
    'process_id': processId,       // process_id opsional
  }),
);
```

### Contoh Response Sukses

```json
{
  "success": true,
  "result": {
    "persentase_hijau"  : 83.42,
    "persentase_kuning" : 16.58,
    "jumlah_daun"       : 5,
    "kategori_klorosis" : "Sehat",
    "diagnosis"         : "Vegetatif Optimal",
    "tindakan"          : "Pertahankan kondisi ideal instalasi hidroponik.",
    "urgensi"           : "Normal"
  }
}
```

### Contoh Response Gagal (gambar tidak terdeteksi)

```json
{
  "success": true,
  "result": {
    "persentase_hijau"  : 0.0,
    "persentase_kuning" : 0.0,
    "jumlah_daun"       : 0,
    "kategori_klorosis" : "Tidak Terdeteksi",
    "diagnosis"         : "Gambar Tidak Valid",
    "tindakan"          : "Watershed tidak mendeteksi area daun...",
    "urgensi"           : "Waspada"
  }
}
```

---

## Catatan Penting

- **workers = 1**: OpenCV tidak thread-safe, jangan naikkan worker tanpa memastikan isolasi.
- **timeout = 120**: Pemrosesan citra bisa memakan ~5–15 detik. Jangan kurangi.
- **Free tier Render**: Service akan *sleep* setelah 15 menit tidak aktif. Request pertama setelah sleep akan lambat (~30 detik). Upgrade ke paid tier jika tidak ingin ini terjadi.
- **opencv-python-headless**: Versi `headless` wajib dipakai di server (tidak ada display/GUI).
