"""
=============================================================================
  Bitleaf — Flask API for Render Deployment
=============================================================================
  Endpoint:
    POST /analyze
      Body (JSON): { "image_url": "...", "upload_key": "...", "process_id": "..." }
      → Menjalankan CV pipeline + decision engine
      → Menulis hasil ke Firebase (uploads/<key> & current_result)
      → Mengembalikan JSON hasil analisis

    GET /health
      → Health check untuk Render (wajib ada agar service tidak dianggap down)
=============================================================================
"""

import os
import json
import datetime
import requests
import cv2
import numpy as np
import firebase_admin
from firebase_admin import credentials, db as firebase_db
from flask import Flask, request, jsonify

# =============================================================================
# INISIALISASI FLASK
# =============================================================================
app = Flask(__name__)

# =============================================================================
# INISIALISASI FIREBASE (sekali saat startup)
# =============================================================================
def init_firebase():
    """
    Menginisialisasi Firebase Admin SDK dari environment variable.
    FIREBASE_CREDENTIALS harus berisi konten JSON service account (bukan path file).
    """
    if firebase_admin._apps:
        return  # sudah diinisialisasi

    raw = os.environ.get("FIREBASE_CREDENTIALS")
    if not raw:
        raise RuntimeError(
            "Environment variable FIREBASE_CREDENTIALS tidak ditemukan. "
            "Pastikan sudah diset di Render dashboard."
        )

    cred_dict = json.loads(raw)
    cred = credentials.Certificate(cred_dict)
    firebase_admin.initialize_app(cred, {
        "databaseURL": os.environ.get(
            "FIREBASE_DATABASE_URL",
            "https://skripsi-bitleaf-default-rtdb.asia-southeast1.firebasedatabase.app/"
        )
    })
    print("✔ Firebase terhubung.")

init_firebase()


# =============================================================================
# KONSTANTA THRESHOLD HSV
# =============================================================================
LOWER_GREEN  = np.array([40,  40,  40])
UPPER_GREEN  = np.array([80, 255, 255])

LOWER_YELLOW = np.array([20, 100, 100])
UPPER_YELLOW = np.array([30, 255, 255])

MIN_LEAF_SEGMENT_PIXELS = 500


# =============================================================================
# KLASIFIKASI KEPARAHAN KLOROSIS
# =============================================================================
def classify_chlorosis(S: float) -> str:
    if S <= 25.0:
        return "sehat"
    elif S <= 50.0:
        return "klorosis_ringan_sedang"
    else:
        return "klorosis_parah"


# =============================================================================
# SISTEM KEPUTUSAN — SUB-PROSES 1: SEHAT
# =============================================================================
def decision_sehat(sensor: dict) -> dict:
    tds      = sensor.get("tds", 0)
    ph       = sensor.get("ph", 6.0)
    suhu_air = sensor.get("suhu_air", 25.0)

    ada_anomali = (
        tds < 1050 or tds > 1400 or
        ph  < 5.5  or ph  > 6.5  or
        suhu_air > 30.0
    )

    if not ada_anomali:
        return {
            "diagnosis": "Vegetatif Optimal",
            "tindakan" : "Pertahankan kondisi ideal instalasi hidroponik.",
            "urgensi"  : "normal"
        }
    return {
        "diagnosis": "Peringatan Dini Fase Laten",
        "tindakan" : "Segera stabilkan nilai tandon air sebelum gejala visual muncul.",
        "urgensi"  : "waspada"
    }


# =============================================================================
# SISTEM KEPUTUSAN — SUB-PROSES 2: KLOROSIS RINGAN–SEDANG
# =============================================================================
def decision_klorosis_ringan_sedang(sensor: dict) -> dict:
    tds        = sensor.get("tds", 0)
    ph         = sensor.get("ph", 6.0)
    suhu_air   = sensor.get("suhu_air", 25.0)
    suhu_udara = sensor.get("suhu_udara", 28.0)
    kelembapan = sensor.get("kelembapan", 70.0)

    if tds < 1050:
        return {"diagnosis": "Defisiensi Nutrisi Makro",
                "tindakan" : "Tambahkan larutan nutrisi AB-Mix ke dalam tandon.",
                "urgensi"  : "segera"}
    if tds > 1400:
        return {"diagnosis": "Toksisitas Nutrisi",
                "tindakan" : "Tambahkan air baku untuk mengencerkan larutan nutrisi di tandon.",
                "urgensi"  : "segera"}
    if ph < 5.5:
        return {"diagnosis": "Nutrient Lockout Asam",
                "tindakan" : "Berikan cairan pH Up untuk menaikkan pH larutan.",
                "urgensi"  : "segera"}
    if ph > 6.5:
        return {"diagnosis": "Nutrient Lockout Basa",
                "tindakan" : "Berikan cairan pH Down untuk menurunkan pH larutan.",
                "urgensi"  : "segera"}
    if suhu_air > 30.0:
        return {"diagnosis": "Stres Termal Radikal",
                "tindakan" : "Dinginkan suhu air tandon (tambahkan es batu atau pindahkan tandon ke tempat teduh).",
                "urgensi"  : "segera"}
    if suhu_udara > 35.0:
        if kelembapan < 60.0:
            return {"diagnosis": "Stres Transpirasi Ekstrem",
                    "tindakan" : "Lakukan pengabutan (misting) di sekitar instalasi untuk meningkatkan kelembapan.",
                    "urgensi"  : "segera"}
        return {"diagnosis": "Stres Panas Lingkungan",
                "tindakan" : "Tingkatkan sirkulasi udara (tambahkan kipas atau buka ventilasi).",
                "urgensi"  : "perhatian"}

    return {"diagnosis": "Klorosis Faktor Eksternal",
            "tindakan" : "Lakukan inspeksi hama dan periksa intensitas serta arah pencahayaan.",
            "urgensi"  : "perhatian"}


# =============================================================================
# SISTEM KEPUTUSAN — SUB-PROSES 3: KLOROSIS PARAH
# =============================================================================
def decision_klorosis_parah(sensor: dict) -> dict:
    tds        = sensor.get("tds", 0)
    ph         = sensor.get("ph", 6.0)
    suhu_air   = sensor.get("suhu_air", 25.0)
    suhu_udara = sensor.get("suhu_udara", 28.0)

    if (tds < 1050) or (ph < 5.5) or (ph > 6.5):
        return {"diagnosis": "Malnutrisi Mayor Akut",
                "tindakan" : "Kuras dan ganti seluruh larutan nutrisi di tandon segera.",
                "urgensi"  : "darurat"}
    if (suhu_air > 30.0) or (suhu_udara > 35.0):
        return {"diagnosis": "Kerusakan Termal Parah",
                "tindakan" : "Pindahkan instalasi hidroponik ke area yang lebih teduh segera.",
                "urgensi"  : "darurat"}

    return {"diagnosis": "Infeksi Patogen Lanjut",
            "tindakan" : "Potong dan buang daun yang terinfeksi agar tidak menyebar ke tanaman lain.",
            "urgensi"  : "darurat"}


# =============================================================================
# MESIN ATURAN FUSI DATA MULTIMODAL
# =============================================================================
def multimodal_decision_engine(S: float, Pg: float, jumlah_daun: int, sensor: dict) -> dict:
    kategori  = classify_chlorosis(S)
    keputusan = {
        "sehat"                 : decision_sehat,
        "klorosis_ringan_sedang": decision_klorosis_ringan_sedang,
        "klorosis_parah"        : decision_klorosis_parah,
    }[kategori](sensor)

    label_map = {
        "sehat"                 : "Sehat",
        "klorosis_ringan_sedang": "Klorosis Ringan-Sedang",
        "klorosis_parah"        : "Klorosis Parah"
    }
    urgensi_map = {
        "normal"   : "Normal",
        "waspada"  : "Waspada",
        "perhatian": "Perlu Perhatian",
        "segera"   : "Tindakan Segera",
        "darurat"  : "Darurat"
    }

    return {
        "persentase_hijau"  : round(Pg, 2),
        "persentase_kuning" : round(S, 2),
        "jumlah_daun"       : jumlah_daun,
        "kategori_klorosis" : label_map[kategori],
        "diagnosis"         : keputusan["diagnosis"],
        "tindakan"          : keputusan["tindakan"],
        "urgensi"           : urgensi_map.get(keputusan["urgensi"], keputusan["urgensi"]),
    }


# =============================================================================
# PIPELINE PEMROSESAN CITRA
# =============================================================================
def process_image(img_bgr: np.ndarray) -> dict:
    # 1. Resize & Gaussian Blur
    resized = cv2.resize(img_bgr, (640, 480), interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(resized, (5, 5), 0)

    # 2. BGR → HSV
    hsv = cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)

    # 3. Segmentasi warna
    mask_green  = cv2.inRange(hsv, LOWER_GREEN,  UPPER_GREEN)
    mask_yellow = cv2.inRange(hsv, LOWER_YELLOW, UPPER_YELLOW)

    # 4. Morfologi: Erosi → Dilasi
    kernel      = np.ones((5, 5), np.uint8)
    mask_green  = cv2.dilate(cv2.erode(mask_green,  kernel, iterations=1), kernel, iterations=1)
    mask_yellow = cv2.dilate(cv2.erode(mask_yellow, kernel, iterations=1), kernel, iterations=1)

    # 5. Watershed
    combined_mask = cv2.bitwise_or(mask_green, mask_yellow)
    k_ws          = np.ones((3, 3), np.uint8)
    opening       = cv2.morphologyEx(combined_mask, cv2.MORPH_OPEN, k_ws, iterations=2)
    sure_bg       = cv2.dilate(opening, k_ws, iterations=3)
    dist_tr       = cv2.distanceTransform(opening, cv2.DIST_L2, 5)
    _, sure_fg    = cv2.threshold(dist_tr, 0.5 * dist_tr.max(), 255, 0)
    sure_fg       = np.uint8(sure_fg)
    unknown       = cv2.subtract(sure_bg, sure_fg)

    _, markers    = cv2.connectedComponents(sure_fg)
    markers       = markers + 1
    markers[unknown == 255] = 0
    markers       = cv2.watershed(resized.copy(), markers)

    # Mask total daun (hanya marker > 1, background diabaikan)
    total_leaf_mask = np.zeros_like(combined_mask, dtype=np.uint8)
    total_leaf_mask[markers > 1] = 255

    # 6. Leaf Counting
    unique_labels = np.unique(markers)
    leaf_labels   = unique_labels[unique_labels > 1]
    jumlah_daun   = sum(
        1 for lbl in leaf_labels
        if np.sum(markers == lbl) >= MIN_LEAF_SEGMENT_PIXELS
    )

    # 7. Mask warna dalam segmen daun
    ws_green_mask  = cv2.bitwise_and(mask_green,  total_leaf_mask)
    ws_yellow_mask = cv2.bitwise_and(mask_yellow, total_leaf_mask)

    # 8. Hitung piksel (background tidak dihitung)
    Ph = cv2.countNonZero(ws_green_mask)
    Pd = cv2.countNonZero(ws_yellow_mask)
    Pl = cv2.countNonZero(total_leaf_mask)

    valid = Pl > 0
    if valid:
        S  = (Pd / Pl) * 100.0
        Pg = (Ph / Pl) * 100.0
    else:
        S = Pg = 0.0

    return {
        "S": S, "Pg": Pg, "Pd": Pd, "Ph": Ph, "Pl": Pl,
        "jumlah_daun": jumlah_daun,
        "valid": valid,
    }


# =============================================================================
# AMBIL DATA SENSOR DARI FIREBASE
# =============================================================================
def get_sensor_data() -> dict:
    try:
        data = firebase_db.reference("Sensor").get()
        if data:
            return {
                "ph"        : float(data.get("PH",  {}).get("pH",        6.0)),
                "tds"       : float(data.get("TDS", {}).get("ppm",    1200.0)),
                "suhu_air"  : float(data.get("SuhuAir", {}).get("suhuAir",  25.0)),
                "suhu_udara": float(data.get("DHT", {}).get("suhuUdara",  28.0)),
                "kelembapan": float(data.get("DHT", {}).get("kelembapan", 70.0)),
            }
    except Exception as e:
        print(f"[WARN] Gagal membaca sensor: {e}")

    return {"ph": 6.0, "tds": 1200.0, "suhu_air": 25.0, "suhu_udara": 28.0, "kelembapan": 70.0}


# =============================================================================
# ENDPOINT: POST /analyze
# =============================================================================
@app.route("/analyze", methods=["POST"])
def analyze():
    body = request.get_json(force=True, silent=True) or {}

    image_url  = body.get("image_url")
    upload_key = body.get("upload_key")
    process_id = body.get("process_id")

    if not image_url or not upload_key:
        return jsonify({"error": "Field 'image_url' dan 'upload_key' wajib diisi."}), 400

    try:
        # ── Load gambar dari URL ───────────────────────────────────────────
        resp      = requests.get(image_url, timeout=15)
        img_array = np.asarray(bytearray(resp.content), dtype=np.uint8)
        img_bgr   = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

        if img_bgr is None:
            return jsonify({"error": "Gagal mendekode gambar dari URL yang diberikan."}), 422

        # ── Pipeline CV ────────────────────────────────────────────────────
        cv_result   = process_image(img_bgr)
        sensor      = get_sensor_data()
        now_str     = str(datetime.datetime.now())

        if cv_result["valid"]:
            hasil = multimodal_decision_engine(
                cv_result["S"], cv_result["Pg"], cv_result["jumlah_daun"], sensor
            )
        else:
            hasil = {
                "persentase_hijau"  : 0.0,
                "persentase_kuning" : 0.0,
                "jumlah_daun"       : 0,
                "kategori_klorosis" : "Tidak Terdeteksi",
                "diagnosis"         : "Gambar Tidak Valid",
                "tindakan"          : "Watershed tidak mendeteksi area daun. Pastikan daun kangkung terlihat jelas dalam frame dan pencahayaan cukup.",
                "urgensi"           : "Waspada",
            }

        # ── Tulis ke Firebase ──────────────────────────────────────────────
        payload = {
            **hasil,
            "status"           : "done",
            "process_id"       : process_id,
            "processed_at"     : now_str,
            "sensor_ph"        : sensor["ph"],
            "sensor_tds"       : sensor["tds"],
            "sensor_suhu_air"  : sensor["suhu_air"],
            "sensor_suhu_udara": sensor["suhu_udara"],
            "sensor_kelembapan": sensor["kelembapan"],
        }

        firebase_db.reference(f"uploads/{upload_key}").update(payload)
        firebase_db.reference("current_result").set({
            **hasil,
            "status"      : "done",
            "process_id"  : process_id,
            "processed_at": now_str,
        })

        return jsonify({"success": True, "result": hasil}), 200

    except Exception as e:
        # Tandai upload sebagai failed di Firebase
        try:
            firebase_db.reference(f"uploads/{upload_key}").update({
                "status"       : "failed",
                "error_message": str(e),
                "processed_at" : str(datetime.datetime.now()),
            })
        except Exception:
            pass

        return jsonify({"error": str(e)}), 500


# =============================================================================
# ENDPOINT: GET /health
# =============================================================================
@app.route("/health", methods=["GET"])
def health():
    """Health check wajib untuk Render agar service tidak dianggap crash."""
    return jsonify({"status": "ok", "service": "bitleaf-cv-api"}), 200


# =============================================================================
# ENTRY POINT
# =============================================================================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
