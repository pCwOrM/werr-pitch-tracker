# WERR Pitch Tracker (`tracker.werr.io`) — Uçtan Uca Mimari, Teknolojik Fark ve Stratejik Kazanım Dosyası

**Belge Kodu:** `WERR-PITCH-DOSSIER-2026-TR`  
**Tarih:** 2 Aralık 2026  
**Yazar / Ekip:** Volkan Dağlı (`@pCwOrM`) · ITouch Systems Research & Development Group  
**Canlı Portal:** [`https://tracker.werr.io/`](https://tracker.werr.io/) · **Canlı WSS/Health:** [`https://tracker-ws.werr.io/health`](https://tracker-ws.werr.io/health) · **GitHub:** [`pCwOrM/werr-pitch-tracker`](https://github.com/pCwOrM/werr-pitch-tracker)  
**Terminoloji Standardı:** `WERR-STD-2026-REV3` (*Procedural Boundary Dynamics*, *Polynomial Escape-Time Kernel*, *$\mathbb{Z}/9\mathbb{Z}$ Modular Residue Chassis*, *Zero-Storage $O(1)$ Procedural Synthesis*)

---

## 1. Yönetici Özeti ve Vizyon

Sektördeki mevcut **Match Tracker / Pitch Tracker** ürünleri (Sportradar/Betradar LMT, DATA.BET, Score24, Genius Sports), dışarıdan gelen olay/koordinat akışını ekrana çizen **pasif birer görselleştirme katmanıdır**. "Ne oldu?" sorusunu animasyonla gösterirler; ancak sahadaki mekânsal-zamansal baskının **kırılma eşiğini** ölçmezler, gelen akıştaki fiziksel imkânsızlıkları (*spoof/teleport*) deterministik olarak temizlemezler ve VAR iptali gibi durum geçişlerini matematiksel olarak ispatlamazlar.

**WERR Pitch Tracker**, bu pasif görselleştirme paradigmasını kökten değiştirerek **gerçek zamanlı, sıfır-depolamalı ($O(1)$), biçimsel olarak doğrulanmış (Lean 4 `0 sorry`) bir Mekânsal-Zamansal Dinamik Sistem Gözlemcisi** inşa eder:
- **0 TL / 0 VRAM Başlangıç Altyapısı:** GitHub Pages + Cloudflare Edge + Cloudflare Tunnel (`mechsrv`) üzerinde çalışır; Windows Firewall, VirtualBox NAT veya Plesk/Apache2 ayarı gerektirmez.
- **Hibrit Çoklu-Kaynak Besleme:** Tek bir standart `PitchStream v1.0` WebSocket şeması üzerinde **Sentetik 20 Hz Motor + Açık Veri Replay (`kloppy` / SkillCorner / Metrica / StatsBomb) + Çift Canlı API (`Sportmonks` & `API-Football`)** aynı anda ve kesintisiz çalışır.
- **WERR Teknolojisi ile Anlık Sınıflandırma:** Tarayıcı içinde `< 1 ms` gecikmeyle çalışan **24-byte Prosedürel Sınır Dinamikleri ($z_{n+1}=z_n^2+c$)** ve **$\mathbb{Z}/9\mathbb{Z}$ Modüler Rezonans Şasisi ($\mathcal{I}_3 = \{0, 3, 6\}$)**, oyunun taktiksel kırılma rejimini canlı olarak yakalar.

---

## 2. Uçtan Uca Hibrit Mimari (`tracker.werr.io` + `mechsrv` + `pcworm`)

Sistem, donanım karakterine göre 3 temiz katmana ayrılmıştır:

```mermaid
flowchart TB
    subgraph L1["Katman 1: Kenar UI & B2B Widget (GitHub Pages + Cloudflare Edge)"]
        UI["tracker.werr.io\n60fps HTML5 Canvas2D (2D / 2.5D İzometrik)"]
        KJS["src/werr_pitch_kernel.js\n24-Byte Z/9Z Kernel (< 1 ms, 0 VRAM)"]
        WDG["<werr-pitch-tracker>\nShadow DOM White-Label Widget"]
        UI <--> KJS
        WDG <--> KJS
    end

    subgraph CF["Güvenli Tünel Katmanı (Sıfır Firewall / Sıfır NAT / Sıfır Sudo)"]
        TUN["Cloudflare Tunnel (werr-pitch-ws)\nwss://tracker-ws.werr.io/ws\nhttps://tracker-ws.werr.io/health & /fixtures"]
    end

    subgraph L2["Katman 2: Canlı Veri & WebSocket Sunucusu (mechsrv · 4 vCPU, 5.1 GiB Boş RAM)"]
        WS["backend/ws_server.py (127.0.0.1:8765)\n180s Önbellekli /fixtures + Hybrid Stream"]
        FLT["Paper 16 FeedIntegrityFilter\n(> 45 m/s Teleport & Geri Saat Koruması)"]
        MRV["MatchStateMachine (MatchRV)\nVAR Rollback + Kırmızı Kart Alt Sınırı"]
        ADP["Evrensel Adaptörler\nSportmonks + API-Football + kloppy + Sentetik"]
        ADP --> FLT --> MRV --> WS
    end

    subgraph L3["Katman 3: Faz 3 Bare-Metal CPU Bilgisayarlı Görü (pcworm Dedicated)"]
        CV["cv_pipeline/werr_hybrid_tracker.py\nOpenVINO FP16/INT8 YOLO + ByteTrack + Homografi"]
        SCH["WERR Hibrit Anahtar-Kare Zamanlayıcı\n(τ ∈ {6,0} Tetiklemeli, 3-5x CPU Tasarrufu)"]
        CV <--> SCH
    end

    L1 <-->|"TLS / WSS (101 Switching Protocols)"| CF
    CF <-->|"QUIC (cdg09 / fra03 / fra22)"| WS
    L3 -.->|"Faz 3 Canlı (x,y) Akışı"| WS
```

### Hibrit Veri Akış Sırası (Kesintisiz Fallback Mekanizması)

```mermaid
sequenceDiagram
    participant U as Tarayıcı (tracker.werr.io)
    participant T as Cloudflare Tunnel (tracker-ws.werr.io)
    participant M as mechsrv (ws_server.py)
    participant A as Sportmonks / API-Football

    U->>T: GET /fixtures?provider=all
    T->>M: İstek (180s Önbellek Kontrolü)
    M->>A: Canlı & Güncel Maç Listesi
    A-->>M: 22+ Normalize Maç JSON
    M-->>U: Tek Tıkla Seçilebilir Maç Listesi

    U->>T: WSS /ws?mode=live&provider=auto&fixture=ID
    T->>M: WebSocket Upgrade (101)
    loop Her 15s (API) / Her 100ms (10 Hz Interpolasyon)
        M->>A: Canlı Skor, Dakika, Olaylar, Koordinat
        alt API Anahtarı Yok veya 403/Boş
            M->>M: live_fallback_synthetic (Kesintisiz Sentetik Akış)
        end
        M->>M: Paper 16 FeedIntegrityFilter + MatchRV + Z/9Z
        M-->>U: PitchStream v1.0 JSON + WERR Telemetri
    end
```

---

## 3. WERR Teknolojisi ile Yarattığımız Özgün Fark (Standart Sistemlerde Olmayan 5 Çekirdek Kabiliyet)

### 3.1. 24-Byte $O(1)$ Prosedürel Sınır Dinamikleri ($z_{n+1} = z_n^2 + c$)
Geleneksel analiz motorları tehlike/baskı tahmini için milyonlarca parametreli sinir ağları veya ağır sunucu GPU kümeleri gerektirir. WERR Pitch Tracker ise topun $(x, y)$ koordinatlarını ve çevreleyen oyuncu yoğunluğunu 24-byte'lık bir tohum `(cx, cy, zoom)` üzerinden kuadratik kaçış zamanı çekirdeğine (*Polynomial Escape-Time Kernel*) haritalar:
- **Sıfır Depolama ($O(1)$ bellek):** Önceden eğitilmiş dev model ağırlıkları tutmaz.
- **Tarayıcı İçi `< 1 ms` & `0 VRAM`:** Hesaplama doğrudan istemcide veya hafif CPU'da milisaniye altında tamamlanır.

### 3.2. $\mathbb{Z}/9\mathbb{Z}$ Modüler Rezonans Şasisi ($\mathcal{I}_3 = \{0, 3, 6\}$)
Standart tracker'lar yalnızca *"Tehlikeli Atak"* yazar. WERR Pitch Tracker ise oyunun dinamik baskı rejimini $\mathbb{Z}/9\mathbb{Z}$ halkasının rezonant alt-ideali $\mathcal{I}_3 = \{0, 3, 6\}$ üzerinde üç keskin faza ayırır:

| Rejim (`mod 9`) | Teknik Adı | Saha Anlamı | Taktiksel & Görsel Yansıma |
| :---: | :--- | :--- | :--- |
| **`τ ≡ 3`** | **LAMINAR** *(Kararlı Faz)* | Dengeli top dolaşımı, savunma bloğu kırılmamış. | Yeşil saha halesi; Faz 3 CV'de ara kareler $O(1)$ kestirimle geçilir. |
| **`τ ≡ 6`** | **BIFURCATION** *(Kritik Sınır)* | Yüksek pres, hatlar arası kopma, hızlı geçiş eşiği. | Kehribar uyarı halesi; taktiksel kırılma alarmı ve CV tam detektör tetiklemesi. |
| **`τ ≡ 0`** | **RUPTURE** *(Eşik Kırılımı)* | Ceza sahası içi penetrasyon, yüksek xG şut, penaltı veya gol. | Kırmızı darbe halesi + olay afişi (`GOAL!`, `PENALTY`, `RED CARD`). |

### 3.3. Paper 16 Deterministik Akış Bütünlüğü & Spoofing Filtresi (`FeedIntegrityFilter`)
Canlı spor veri akışlarında veya bilgisayarlı görü (MOT/GSR) çıktılarında sıkça görülen **paket gecikmesi, topun saha içinde ışınlanması (*teleporting ball*), saha dışı koordinat sıçraması ve geri zaman damgası** sorunlarına karşı FIFA `105m × 68m` fiziksel sınırlarını denetleyen deterministik kalkan:
- `> 45 m/s` (`162 km/h`) fiziksel imkânsız sıçramaları reddeder ve son geçerli konuma kenetler.
- `[0..100, 0..100]` dışına taşan koordinatları ve `t_sec < last_t` geri zaman damgalarını filtreler (`anomalies_filtered` sayacı ile canlı raporlanır).

### 3.4. Lean 4 Biçimsel Durum Doğrulaması (`formal/MatchRV.lean`, `0 sorry`)
Canlı skor ve maç durumu (özellikle **VAR iptalleri** ve **kırmızı kartlar**), arayüzlerde en sık tutarsızlık üreten alandır. `formal/MatchRV.lean` modülünde Mathlib bağımlılığı olmadan saf Lean 4 ile makine-onaylı (`0 sorry`) 4 teorem ispatlanmıştır:
1. `zmod9_regime_in_I3`: Her taktiksel sınıf mutlaka $\{0, 3, 6\} \subset \mathbb{Z}/9\mathbb{Z}$ içine düşer.
2. `var_rollback_exact`: Bir gol işlenip hemen ardından VAR ile geri alındığında skor birebir önceki durumuna döner (`rollbackGoal (applyGoal s t) t = s`).
3. `red_card_lower_bound`: Arka arkaya kaç kırmızı kart gelirse gelsin sahadaki oyuncu sayısı `7 <= players <= 11` sınırında kalır.
4. `clock_monotonic`: Tüm geçerli durum geçişleri maç saatini ileri/monoton korur (`s.clock <= s'.clock`).

### 3.5. Faz 3 WERR Hibrit Anahtar-Kare CV Zamanlayıcısı (`pcworm` Dedicated)
GPU olmadan bare-metal CPU üzerinde çalışan OpenVINO + ByteTrack + Homografi hattında, her karede ağır YOLO çalıştırmak yerine yalnızca anahtar karelerde veya $\mathbb{Z}/9\mathbb{Z}$ rejimi **`τ ∈ {6, 0}`** (kritik sınır / kırılım) sinyali verdiğinde tam algılama tetiklenir; laminar (`τ ≡ 3`) fazlarda $O(1)$ kinematik kestirim kullanılır (CPU yükünde 3–5×'e varan tasarruf potansiyeli).

---

## 4. Sektör Kıyaslama Matrisi: Rakipleri Nerede Ezip Geçiyoruz?

| Özellik / Kriter | **WERR Pitch Tracker (`tracker.werr.io`)** | **Sportradar / Betradar LMT** | **DATA.BET** | **Score24** | **Genius Sports** |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Giriş & Barındırma Maliyeti** | **$0 Başlangıç** (GitHub Pages + CF Tunnel + Free API/Open Data) | Yüksek Kurumsal Lisans (Binlerce €/ay) | Kurumsal Sportsbook Paketi | Ticari Widget Lisansı | Yüksek Resmî Lig Lisansı |
| **Taktiksel Kırılma Radarı** | **Var: $\mathbb{Z}/9\mathbb{Z}$ (`τ=3/6/0`) + 24-Byte O(1) Sınır Dinamikleri** | Yok (Sadece pasif olay/atak yönü) | Yok | Yok | Kısıtlı (Ek ücretli modül) |
| **Akış Bütünlüğü & Spoof Filtresi** | **Var: Paper 16 Deterministik Fizik Filtresi (`> 45 m/s`)** | Kapalı kara kutu | Yok | Yok | Kapalı |
| **Biçimsel Durum Doğrulaması** | **Var: Lean 4 (`0 sorry`) VAR Rollback & Kırmızı Kart İspatı** | Yok | Yok | Yok | Yok |
| **Açık Veri & Kendi CV Hattı** | **Tam Destek (`kloppy`, SkillCorner, Metrica, StatsBomb, OpenVINO)** | Kapalı ekosistem | Kapalı ekosistem | Kapalı | Kapalı |
| **Gömülebilirlik (White-Label)** | **2 Satır Shadow DOM `<werr-pitch-tracker>` (0 Bağımlılık)** | Ağır iframe / SDK | Ağır widget paketi | iframe | Özel entegrasyon |
| **İstemci Hesaplama Yükü** | **`< 1 ms`, `0 VRAM`, 60fps Canvas2D (2D + 2.5D İzometrik)** | Orta-Yüksek | Orta | Düşük-Orta | Orta-Yüksek |

---

## 5. Hedef Kitleler ve Somut Kazanımlar

### 1. Teknik Direktörler, Yardımcı Antrenörler ve Maç Analistleri
- **Kazanım:** Geleneksel istatistikler maç bittikten sonra gelir; WERR $\mathbb{Z}/9\mathbb{Z}$ radarı ise maç **oynanırken** hangi dakikalarda takımın laminar dengeden (`τ≡3`) çıkıp kritik baskı/bifürkasyon (`τ≡6`) veya savunma kırılımı (`τ≡0`) fazına girdiğini anlık gösterir.
- **Ek Araçlar:** Canlı **Voronoi Alan Kontrolü** ve **Top Isı Haritası** katmanları tek tıkla açılır; maç sonrası `kloppy`/JSON dosyası sürükle-bırak ile 10 Hz'de taranabilir (*scrubbing*).

### 2. Spor Medyası, Canlı Skor Portalları ve Dijital Yayıncılar
- **Kazanım:** Yayın hakları veya yüksek Sportradar lisans maliyetleri olmadan, yalnızca 2 satır HTML (`<werr-pitch-tracker>`) ekleyerek sitelerine **2.5D izometrik canlı maç simülasyonu** ve anlık baskı çubuğu kazandırırlar.
- **Tasarruf:** Ön yüz tamamen statik edge (CDN) üzerinden aktığı için yüksek maç trafiğinde sunucu maliyeti patlamaz.

### 3. Kulüp Scout Ekipleri ve Altyapı / Amatör Akademiler
- **Kazanım:** Oyunculara pahalı GPS yelekleri giydirmeden veya stadyuma çoklu optik kamera kurmadan, Faz 3 CPU CV hattı (`pcworm` / standart sunucu) ile tek sabit kamera görüntüsünden 2B saha yörüngesi ve takım kompaktlığı çıkarılabilir.

### 4. B2B Platform Sağlayıcıları ve ITouch Systems Ticari Lisanslama
- **Kazanım:** Beyaz etiketli (*white-label*), çoklu-spor (futbol $\to$ basketbol, tenis, voleybol, e-spor) genişlemeye hazır, ücretsiz planlardan kurumsal feed'lere kadar tek şema (`PitchStream v1.0`) ile bağlanan ölçeklenebilir bir B2B ürün hattı.

### 5. Akademik Spor Bilimi ve Bilgisayarlı Görü Araştırmacıları
- **Kazanım:** SkillCorner, Metrica Sports ve StatsBomb açık veri setlerini `kloppy` üzerinden tek formatta birleştirip tarayıcıda 60fps oynatabilen, üstelik durum makinesi Lean 4 ile biçimsel olarak doğrulanmış açık kaynaklı bir deney laboratuvarı.

### 6. Yatırımcılar ve WERR Ekosistemi Paydaşları
- **Kazanım:** 21 eserlik WERR/FNS/OED/Lean 4 bilimsel külliyatının (*"24-byte prosedürel zekâ + `0 sorry` biçimsel doğrulama"*) finans veya soyut matematik bilmeyen herkes tarafından **10 saniyede görülüp anlaşılabilen** en somut gerçek-dünya vitrini.

---

## 6. Canlı Doğrulama Envanteri (2 Aralık 2026 İtibarıyla)

| Bileşen | Durum | Doğrulanan Çıktı |
| :--- | :--- | :--- |
| **`https://tracker.werr.io/`** | **CANLI** | `HTTP 200`, 2D/2.5D Canvas, Z/9Z Radar, Voronoi, Heatmap, EN/TR, B2B Widget |
| **`https://tracker-ws.werr.io/health`** | **CANLI** | `HTTP 200`, `providers: {sportmonks: true, apifootball: true}` |
| **`https://tracker-ws.werr.io/fixtures?provider=all`** | **CANLI** | `HTTP 200`, 22 canlı/güncel maç (180s önbellekli) |
| **`wss://tracker-ws.werr.io/ws`** | **CANLI** | `HTTP/1.1 101 Switching Protocols` (`replay`, `synthetic`, `live:apifootball`, `live:sportmonks`) |
| **`formal/MatchRV.lean`** | **DOĞRULANDI** | `lean formal/MatchRV.lean` → `EXIT 0`, **0 `sorry`** (4 Teorem) |
| **`tests/test_werr_kernel.py` & `tests/test_js_kernel.mjs`** | **GEÇTİ** | Python `6/6 OK` (`0.05s`) · Node.js `ALL JS KERNEL TESTS PASSED` |
| **`cv_pipeline/werr_hybrid_tracker.py --dry-run`** | **DOĞRULANDI** | 25 Hz sentetik taramada WERR anahtar-kare zamanlayıcı çalışır durumda |

---

*Bu dosya `WERR-STD-2026-REV3` standardına uygun olarak hazırlanmış ve `werr-pitch-tracker` reposu ile izole araştırma kasasında mühürlenmiştir.*
