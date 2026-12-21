import streamlit as st
import requests
from io import BytesIO
import zipfile
import re
import concurrent.futures
import os
import json
import time
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# --- CONFIG ---
st.set_page_config(page_title="SHNGM Downloader", page_icon=":material/menu_book:", layout="centered")

# --- CSS & JAVASCRIPT (ANTI-SLEEP) ---
st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap');
    @import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200');
    .material-symbols-rounded {
        font-family: 'Material Symbols Rounded';
        font-weight: normal; font-style: normal; line-height: 1;
        letter-spacing: normal; text-transform: none; display: inline-block;
        white-space: nowrap; word-wrap: normal; direction: ltr;
        font-feature-settings: 'liga'; -webkit-font-smoothing: antialiased;
        vertical-align: -0.15em;
    }
    .stApp { background-color: #181C14 !important; color: #ECDFCC !important; font-family: 'Inter', sans-serif !important; }
    
    /* Input Style */
    .stTextInput input, .stNumberInput input, .stSelectbox div[data-baseweb="select"] { 
        background-color: #3C3D37 !important; color: #ECDFCC !important; 
        border: 1px solid #697565 !important; border-radius: 10px !important; 
    }
    .stTextInput input { min-height: 44px !important; }

    /* Tombol Style */
    .stButton > button, .stDownloadButton > button { 
        background-color: #697565 !important; color: #ECDFCC !important; 
        border: 1px solid #697565 !important; border-radius: 10px !important; 
        font-weight: 600 !important; transition: 0.3s; width: 100%;
        height: auto !important; min-height: 48px !important; padding: 10px !important;
        white-space: normal !important; display: block !important;
    }
    .stButton > button:hover, .stDownloadButton > button:hover { 
        background-color: #3C3D37 !important; border: 1px solid #ECDFCC !important;
        transform: translateY(-2px);
    }

    .manga-card { 
        background-color: #3C3D37; padding: 15px; border-radius: 12px; 
        border-left: 5px solid #697565; margin-bottom: 20px; 
    }

    .guide-box {
        background-color: #2E3025; padding: 15px; border-radius: 10px;
        border: 1px dashed #697565; margin-bottom: 20px; font-size: 14px;
    }
    
    div[data-testid="stProgress"] > div > div > div > div { background-color: #ECDFCC !important; }
    h1, h2, h3, p, label { color: #ECDFCC !important; }

    /* Dialog: overlay penuh + lebih gelap, panel di tengah */
    div[data-testid="stDialog"] {
        background: rgba(0, 0, 0, 0.78) !important;
        backdrop-filter: blur(2px);
        align-items: center !important;
    }
    div[data-testid="stDialog"] > div {
        margin: auto !important;
    }
    /* Tombol konfirmasi hapus = merah */
    div[data-testid="stDialog"] .stButton > button[kind="primary"] {
        background-color: #B33A3A !important;
        border-color: #B33A3A !important;
        color: #FFFFFF !important;
    }
    div[data-testid="stDialog"] .stButton > button[kind="primary"]:hover {
        background-color: #8F2D2D !important;
        border-color: #8F2D2D !important;
    }
    div[data-testid="stCode"] pre, .stCode pre { font-size: 12px !important; }

    /* Responsif untuk mobile */
    @media (max-width: 640px) {
        h1 { font-size: 1.6rem !important; }
        .manga-card { padding: 12px !important; }
        .stButton > button, .stDownloadButton > button {
            min-height: 44px !important;
            font-size: 13px !important;
        }
        .stTextInput input { font-size: 16px !important; }  /* cegah auto-zoom iOS */
        div[data-testid="stRadio"] > div { flex-wrap: wrap !important; }
        div[data-testid="stDialog"] > div { max-width: 94vw !important; }
        .block-container { padding-left: 1rem !important; padding-right: 1rem !important; }
        /* kolom menumpuk di HP agar tidak sempit */
        div[data-testid="stHorizontalBlock"] { flex-direction: column !important; }
        div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
            width: 100% !important;
            flex: 1 1 100% !important;
        }
        /* tombol copy di blok kode lebih besar untuk jari */
        div[data-testid="stCode"] button { min-width: 32px !important; min-height: 32px !important; }
    }
    </style>

    <script>
    // ANTI-SLEEP SCRIPT
    let wakeLock = null;
    const requestWakeLock = async () => {
      try {
        wakeLock = await navigator.wakeLock.request('screen');
      } catch (err) {
        console.error(`${err.name}, ${err.message}`);
      }
    };
    requestWakeLock();
    document.addEventListener('visibilitychange', async () => {
      if (wakeLock !== null && document.visibilityState === 'visible') {
        await requestWakeLock();
      }
    });
    </script>
    """, unsafe_allow_html=True)

# --- CORE FUNCTIONS ---
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://shngm.io/"}

# --- PEMBERSIHAN PENYIMPANAN ---
MAX_AGE_HOURS = 24        # hapus ZIP yang lebih tua dari ini
MAX_TOTAL_MB = 2048       # batas total folder static
MIN_KEEP_MINUTES = 10    # jangan hapus file yang baru dibuat

def micon(name, size=18):
    """Ikon Material Symbols untuk dipakai di dalam markdown HTML."""
    return f"<span class='material-symbols-rounded' style='font-size:{size}px'>{name}</span>"

def sweep_static(max_age_hours=MAX_AGE_HOURS, max_total_mb=MAX_TOTAL_MB):
    """Bersihkan otomatis: hapus ZIP kedaluwarsa, lalu LRU jika melebihi batas."""
    if not os.path.isdir("static"):
        return
    now = time.time()
    sisa = []
    for name in os.listdir("static"):
        path = os.path.join("static", name)
        if not name.lower().endswith(".zip") or not os.path.isfile(path):
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        umur = now - stat.st_mtime
        if umur > max_age_hours * 3600 and umur > MIN_KEEP_MINUTES * 60:
            try:
                os.remove(path)
                continue
            except OSError:
                pass
        sisa.append((stat.st_mtime, stat.st_size, path))

    total = sum(size for _, size, _ in sisa)
    batas = max_total_mb * 1024 * 1024
    for mtime, size, path in sorted(sisa):
        if total <= batas:
            break
        if now - mtime < MIN_KEEP_MINUTES * 60:
            continue
        try:
            os.remove(path)
            total -= size
        except OSError:
            pass

sweep_static()

# Setup Session dengan Retry
def get_session():
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(max_retries=retry)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    return session

http_session = get_session()

def sanitize_filename(name):
    # Dibiarkan menggunakan spasi untuk format judul cantik
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()

def extract_number(text):
    nums = re.findall(r"(\d+\.?\d*)", str(text))
    return float(nums[0]) if nums else 0.0

def fetch_image(url):
    try:
        r = http_session.get(url, headers=HEADERS, timeout=20)
        return r.content if r.status_code == 200 else None
    except: 
        return None

def fetch_all_chapters(manga_id):
    """Ambil SEMUA chapter dengan mengikuti cursor (server membatasi 12 per halaman)."""
    chapters = {}
    cursor = None
    url = f"https://api.shinigami.io/v1/chapter/{manga_id}/list"
    while True:
        params = {"limit": 2000}
        if cursor:
            params["cursor"] = cursor
        js = requests.get(url, headers=HEADERS, params=params, timeout=30).json()
        for c in js.get("data") or []:
            chapters[c["chapter_id"]] = c
        meta = js.get("meta") or {}
        next_cursor = meta.get("next_cursor")
        if not meta.get("has_next") or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    return sorted(chapters.values(), key=lambda x: float(x['chapter_number']))

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

def cari_manga(q):
    """Cari manga berdasarkan judul lewat /v1/manga/list?q=."""
    r = requests.get(
        "https://api.shinigami.io/v1/manga/list",
        headers=HEADERS, params={"q": q, "limit": 50}, timeout=30,
    )
    r.raise_for_status()
    return r.json().get("data") or []

def muat_manga(manga_id):
    """Ambil detail + chapter, simpan ke session. False kalau ID tidak ada."""
    m_res = requests.get(f"https://api.shinigami.io/v1/manga/detail/{manga_id}", headers=HEADERS, timeout=30).json()
    if "data" not in m_res:
        return False
    chapters = fetch_all_chapters(manga_id)
    st.session_state.manga_data = {
        "manga_id": manga_id,
        "title": m_res["data"]["title"],
        "raw": chapters,
        "map": {f"Ch {c['chapter_number']}": c["chapter_id"] for c in chapters},
    }
    st.session_state.dl_list = []
    return True

def norm_judul(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())

# --- STATE MANAGEMENT ---
HISTORY_FILE = os.path.join("static", "history.json")

def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []

def save_history(history):
    try:
        os.makedirs("static", exist_ok=True)
        tmp = HISTORY_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=1)
        os.replace(tmp, HISTORY_FILE)
    except OSError:
        pass

if 'manga_data' not in st.session_state: st.session_state.manga_data = None
if 'dl_list' not in st.session_state: st.session_state.dl_list = []
if 'history' not in st.session_state: st.session_state.history = load_history()

def catat_riwayat(judul, filename, path, label, manga_id=None):
    """Simpan ZIP ke riwayat (JSON di disk + sesi); ganti entri bernama sama."""
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    item = {
        "filename": filename,
        "path": path,
        "title": judul,
        "manga_id": manga_id or "",
        "label": label,
        "size": size,
        "waktu": time.strftime("%Y-%m-%d %H:%M"),
    }
    history = [h for h in load_history() if h.get("filename") != filename]
    history.insert(0, item)
    save_history(history)
    st.session_state.history = history

def backfill_history_ids():
    """Lengkapi manga_id entri lama (sekali per entri), lalu simpan ke JSON."""
    hist = load_history()
    berubah = False
    for h in hist:
        if h.get("manga_id") or not h.get("title"):
            continue
        try:
            hasil = cari_manga(h["title"])
        except Exception:
            continue
        target = norm_judul(h["title"])
        cocok = next((x for x in hasil if norm_judul(x.get("title")) == target), None)
        if not cocok:
            # judul di riwayat bisa terpotong 40 karakter
            cocok = next((x for x in hasil if x.get("manga_id") and (
                norm_judul(x.get("title")).startswith(target)
                or target.startswith(norm_judul(x.get("title")))
            )), None)
        if cocok:
            h["manga_id"] = cocok["manga_id"]
            berubah = True
    if berubah:
        save_history(hist)
        st.session_state.history = hist

if not st.session_state.get("_backfill"):
    st.session_state["_backfill"] = True
    backfill_history_ids()

# --- AKSI DESTRUKTIF + KONFIRMASI ---
def hapus_grup_riwayat(judul):
    hist = [h for h in load_history() if (h.get("title") or "Tanpa judul") != judul]
    save_history(hist)
    st.session_state.history = hist

def hapus_semua_riwayat():
    save_history([])
    st.session_state.history = []

def hapus_semua_zip():
    if os.path.isdir("static"):
        for name in os.listdir("static"):
            if name.lower().endswith(".zip"):
                try:
                    os.remove(os.path.join("static", name))
                except OSError:
                    pass
    st.session_state.dl_list = []

@st.dialog("Konfirmasi")
def dialog_konfirmasi(pesan, aksi):
    st.warning(pesan, icon=":material/warning:")
    _, c_batal, c_ya = st.columns([1.6, 1, 1.5])
    if c_ya.button("Ya, lanjutkan", type="primary", icon=":material/delete_forever:"):
        aksi()
        st.session_state.pending_action = None
        st.rerun()
    if c_batal.button("Batal", icon=":material/close:"):
        st.session_state.pending_action = None
        st.rerun()

# --- UI ---
st.markdown(f"<h1 style='text-align: center;'>{micon('menu_book', 34)} SHNGM</h1>", unsafe_allow_html=True)

# --- PANDUAN AMBIL ID ---
with st.expander("Ketuk untuk menutup panduan mengambil ID komik", expanded=True, icon=":material/lightbulb:"):
    st.markdown("""
1. Buka halaman komik di web Shinigami, lalu lihat URL di browser.
2. Salin **ID** di ujung link (setelah `/series/`), **atau** ketik judul komiknya langsung.
3. Klik **CARI**, buka komik, pilih chapter, lalu mulai proses unduh.
""")
    st.code("https://c.shinigami.asia/series/b5f07831-f952-4919-af7c-aae4cadeb607", language=None)
    st.caption("Cukup bagian ID-nya saja juga boleh, atau tempel URL penuh — keduanya dikenali.")

with st.form("cari_komik", border=False):
    m_id = st.text_input("ID / Judul", placeholder="🔎 Tempel ID atau ketik judul komik...", label_visibility="collapsed")
    submit_cari = st.form_submit_button("CARI", icon=":material/search:", type="primary", width="stretch")

if submit_cari:
    teks = (m_id or "").strip()
    if teks:
        try:
            with st.spinner("Mengambil data..."):
                found = UUID_RE.search(teks)
                if found:
                    st.session_state.search_results = []
                    if not muat_manga(found.group(0)):
                        st.error("ID Manga tidak ditemukan.", icon=":material/search_off:")
                else:
                    st.session_state.search_results = cari_manga(teks)
                    if not st.session_state.search_results:
                        st.error("Komik tidak ditemukan.", icon=":material/search_off:")
        except Exception as e:
            st.error("Terjadi gangguan koneksi.", icon=":material/wifi_off:")

# --- HASIL PENCARIAN JUDUL ---
hasil = st.session_state.get("search_results") or []
if hasil:
    peta = {
        f"{x.get('title')} ({(x.get('manga_id') or '')[:8]})": x
        for x in hasil if x.get("manga_id")
    }
    if peta:
        pilih_label = st.selectbox("Hasil pencarian:", list(peta), icon=":material/travel_explore:")
        pilih = peta[pilih_label]
        col_cv, col_go = st.columns([1, 3])
        if pilih.get("cover_image_url"):
            col_cv.image(pilih["cover_image_url"], width=120)
        with col_go:
            st.caption(f"ID: {pilih['manga_id']}")
            if st.button("Buka komik ini", icon=":material/open_in_new:"):
                try:
                    with st.spinner("Mengambil data..."):
                        if muat_manga(pilih["manga_id"]):
                            st.session_state.search_results = []
                            st.rerun()
                        else:
                            st.error("ID Manga tidak ditemukan.", icon=":material/search_off:")
                except Exception:
                    st.error("Terjadi gangguan koneksi.", icon=":material/wifi_off:")

if st.session_state.manga_data:
    m = st.session_state.manga_data
    total_chapters = len(m['raw']) 
    
    st.markdown(f"""
        <div class='manga-card'>
            <small style='color:#697565'>Judul Terdeteksi:</small><br>
            <b>{m['title']}</b><br><br>
            <small style='color:#697565'>Total Chapter Tersedia:</small><br>
            <b>{total_chapters} Chapter</b>
        </div>
    """, unsafe_allow_html=True)

    zip_chunk = st.radio(
        "Ukuran per file ZIP:",
        [5, 10, 20],
        horizontal=True,
        format_func=lambda n: f"{n} Chapter",
    )

    mode = st.radio("Mode Pilih:", ["Manual", "Batch (Rentang)", "Paket"], horizontal=True)
    
    selected = []
    if mode == "Manual":
        order = st.radio("Urutan:", ["Ascending", "Descending"], horizontal=True)
        current_labels = [f"Ch {c['chapter_number']}" for c in sorted(m['raw'], key=lambda x: float(x['chapter_number']), reverse=(order=="Descending"))]
        
        c1, c2 = st.columns(2)
        if c1.button("Pilih Semua"): st.session_state.msel = current_labels
        if c2.button("Hapus Semua"): st.session_state.msel = []
        selected = st.multiselect("Pilih Chapter:", current_labels, key="msel")
        
    elif mode == "Batch (Rentang)":
        nums = [float(c['chapter_number']) for c in m['raw']]
        col_b1, col_b2 = st.columns(2)
        s_ch = col_b1.number_input("Mulai Ch:", min_value=min(nums), max_value=max(nums), value=min(nums))
        e_ch = col_b2.number_input("Sampai Ch:", min_value=min(nums), max_value=max(nums), value=max(nums))
        selected = [f"Ch {c['chapter_number']}" for c in m['raw'] if s_ch <= float(c['chapter_number']) <= e_ch]
        st.info(f"{len(selected)} Chapter terpilih", icon=":material/lightbulb:")
        
    else: 
        sorted_raw = sorted(m['raw'], key=lambda x: float(x['chapter_number']))
        paket_size = st.radio(
            "Ukuran paket:",
            [20, 40, 60, 80, 100],
            horizontal=True,
            format_func=lambda n: f"{n} Chapter",
        )
        if paket_size >= 60:
            st.warning(
                "Paket besar: proses lebih lama dan disk cepat penuh. ZIP tetap maksimal 20 chapter.",
                icon=":material/warning:",
            )
        chunked_paket = [sorted_raw[i:i + paket_size] for i in range(0, len(sorted_raw), paket_size)]
        
        preset_options = []
        preset_mapping = {}
        for chunk in chunked_paket:
            start = chunk[0]['chapter_number']
            end = chunk[-1]['chapter_number']
            label = f"Chapter {start} - {end} ({len(chunk)} chapter)"
            preset_options.append(label)
            preset_mapping[label] = [f"Ch {c['chapter_number']}" for c in chunk]
            
        p_sel = st.selectbox("Pilih Paket Download:", preset_options)
        if p_sel:
            selected = preset_mapping[p_sel]
            jml_zip = (len(selected) // zip_chunk) + (1 if len(selected) % zip_chunk != 0 else 0)
            st.info(f"Memilih {len(selected)} chapter. Akan dipecah menjadi {jml_zip} file ZIP ({zip_chunk} chapter per ZIP).", icon=":material/lightbulb:")

    if st.button("MULAI PROSES SEKARANG", type="primary", icon=":material/rocket_launch:"):
        if not selected:
            st.warning("Silahkan pilih chapter!", icon=":material/warning:")
        else:
            prog_container = st.container()
            with prog_container:
                st.session_state.dl_list = [] 
                sorted_sel = sorted(selected, key=extract_number)
                
                batches = [sorted_sel[i:i + zip_chunk] for i in range(0, len(sorted_sel), zip_chunk)]
                
                pbar = st.progress(0)
                st_info = st.empty()

                try:
                    if not os.path.exists("static"):
                        os.makedirs("static")

                    # Penyiapan judul untuk CBZ (Cantik, pakai spasi)
                    safe_title_cbz = sanitize_filename(m['title'])
                    if len(safe_title_cbz) > 40:
                        safe_title_cbz = safe_title_cbz[:40].strip()
                        
                    # Penyiapan judul untuk ZIP (Aman untuk server web, TANPA SPASI)
                    safe_title_zip = safe_title_cbz.replace(" ", "_")

                    for b_idx, batch in enumerate(batches):
                        l_start = extract_number(batch[0])
                        l_end = extract_number(batch[-1])
                        
                        str_start = f"{int(l_start):02d}" if l_start.is_integer() else str(l_start)
                        str_end = f"{int(l_end):02d}" if l_end.is_integer() else str(l_end)
                        
                        # FORMAT NAMA ZIP TANPA SPASI (Aman diunduh browser)
                        file_name = f"{safe_title_zip}_Ch_{str_start}-{str_end}.zip"
                        zip_path = os.path.join("static", file_name) 

                        with zipfile.ZipFile(zip_path, "w") as m_zip:
                            for label in batch:
                                st_info.markdown(f"{micon('hourglass_top')} Memproses: `{label}`", unsafe_allow_html=True)
                                res_ch = requests.get(f"https://api.shinigami.io/v1/chapter/detail/{m['map'][label]}", headers=HEADERS).json()["data"]
                                urls = [res_ch["base_url"] + res_ch["chapter"]["path"] + img for img in res_ch["chapter"]["data"]]
                                
                                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
                                    imgs = list(ex.map(fetch_image, urls))

                                cbz_io = BytesIO()
                                with zipfile.ZipFile(cbz_io, "w") as c_zip:
                                    for i, img in enumerate(imgs):
                                        if img: c_zip.writestr(f"{i+1:03d}.jpg", img)
                                
                                # FORMAT NAMA CBZ DENGAN SPASI (Tetap cantik di dalam)
                                angka_ch = extract_number(label)
                                str_ch = f"{int(angka_ch):02d}" if angka_ch.is_integer() else str(angka_ch)
                                format_label = f"C{str_ch}"
                                
                                nama_cbz = f"{format_label} - {safe_title_cbz}.cbz"
                                
                                m_zip.writestr(nama_cbz, cbz_io.getvalue())
                        
                        st.session_state.dl_list.append({
                            "filename": file_name,
                            "path": zip_path,
                            "label": f"Download Ch {str_start} - {str_end}"
                        })
                        catat_riwayat(m['title'], file_name, zip_path, f"Ch {str_start} - {str_end}", m.get('manga_id'))
                        pbar.progress((b_idx + 1) / len(batches))
                    
                    st_info.success("Semua paket selesai diproses!", icon=":material/check_circle:")
                except Exception as e:
                    st.error(f"Terjadi kesalahan saat build: {e}", icon=":material/error:")

    if st.session_state.dl_list:
        st.markdown("<hr>", unsafe_allow_html=True)
        st.subheader("Hasil Download:", icon=":material/folder_zip:")
        for item in st.session_state.dl_list:
            if os.path.exists(item["path"]):
                # Pakai download_button (bukan link /app/static) karena file statis
                # dibatasi 200 MB oleh Streamlit; ZIP 20 chapter bisa lebih besar.
                st.download_button(
                    label=item["label"],
                    data=lambda p=item["path"]: open(p, "rb"),
                    file_name=item["filename"],
                    mime="application/zip",
                    key=f"dl_{item['filename']}",
                    on_click="ignore",
                    icon=":material/download:",
                )

# --- RIWAYAT DOWNLOAD (selalu tersedia, dikelompokkan per komik) ---
with st.expander(f"Riwayat Download ({len(st.session_state.history)})", icon=":material/history:"):
    if not st.session_state.history:
        st.caption("Belum ada riwayat.")
    else:
        grup = {}
        for h in st.session_state.history:
            grup.setdefault(h.get("title") or "Tanpa judul", []).append(h)

        for gi, (judul, items) in enumerate(grup.items()):
            if gi:
                st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)
            total_mb = sum(h["size"] for h in items) / 1024 / 1024
            col_h, col_x = st.columns([5, 1])
            col_h.markdown(f"**{judul}** · {len(items)} ZIP · {total_mb:.0f} MB")
            if col_x.button("", key=f"del_grup_{judul}", icon=":material/delete:", help="Hapus grup ini dari riwayat"):
                st.session_state.pending_action = {"jenis": "grup", "judul": judul}
                st.rerun()
            manga_id = next((h.get("manga_id") for h in items if h.get("manga_id")), "")
            if manga_id:
                st.code(manga_id, language=None)
            else:
                st.caption("ID tidak tersedia")
            for h in items:
                mb = h["size"] / 1024 / 1024
                if os.path.exists(h["path"]):
                    st.download_button(
                        label=f"{h['label']} • {mb:.0f} MB • {h['waktu']}",
                        data=lambda p=h["path"]: open(p, "rb"),
                        file_name=h["filename"],
                        mime="application/zip",
                        key=f"hist_{h['filename']}",
                        on_click="ignore",
                        icon=":material/download:",
                    )
                else:
                    st.caption(f"{h['label']} • {mb:.0f} MB • {h['waktu']} • kedaluwarsa (file sudah dibersihkan)")

    if st.session_state.history and st.button("Hapus Riwayat", icon=":material/history_toggle_off:"):
        st.session_state.pending_action = {"jenis": "semua"}
        st.rerun()

# --- PEMBERSIHAN MANUAL (selalu tersedia) ---
st.markdown("<br>", unsafe_allow_html=True)
if st.button("Bersihkan Server & Mulai Baru", type="secondary", icon=":material/delete_sweep:"):
    st.session_state.pending_action = {"jenis": "server"}
    st.rerun()

# --- DIALOG KONFIRMASI AKSI DESTRUKTIF ---
aksi = st.session_state.get("pending_action")
if aksi:
    jenis = aksi.get("jenis")
    if jenis == "grup":
        dialog_konfirmasi(
            f"Riwayat untuk **{aksi['judul']}** akan dihapus. File ZIP di server tidak ikut terhapus.",
            lambda: hapus_grup_riwayat(aksi["judul"]),
        )
    elif jenis == "semua":
        dialog_konfirmasi(
            "Seluruh riwayat download akan dihapus. File ZIP di server tidak ikut terhapus.",
            hapus_semua_riwayat,
        )
    elif jenis == "server":
        dialog_konfirmasi(
            "Semua file ZIP di server akan dihapus permanen dan riwayatnya menjadi kedaluwarsa. "
            "File yang sudah kamu unduh ke komputer tidak terpengaruh.",
            hapus_semua_zip,
        )

st.markdown(f"<br><p style='text-align: center; color: #697565; font-size: 11px;'>{micon('bolt', 14)} Simple • Fast • No Sleep Mode Active</p>", unsafe_allow_html=True)
