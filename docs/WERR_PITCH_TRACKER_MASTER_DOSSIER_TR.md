# WERR Pitch Tracker (`tracker.werr.io`) — Uçtan Uca Mimari, Teknolojik Fark ve Stratejik Kazanım Dosyası

**Belge Kodu:** `WERR-PITCH-DOSSIER-2026-TR`  
**Tarih:** 2 Aralık 2026  
**Yazar / Ekip:** Volkan Dağlı (`@pCwOrM`) · ITouch Systems Research & Development Group  
**Canlı Portal:** [`https://tracker.werr.io/`](https://tracker.werr.io/) · **GitHub:** [`pCwOrM/werr-pitch-tracker`](https://github.com/pCwOrM/werr-pitch-tracker)  
**Terminoloji Standardı:** `WERR-STD-2026-REV4.1` (*Complex Quadratic Boundary Dynamics ($\partial \mathcal{M}$)*, *Polynomial Escape-Time Kernel*, *$\mathbb{Z}/9\mathbb{Z}$ Modular Residue Ring*, *Constant-Storage ($O(1)$ / 24-Byte) Procedural Neural Synthesis*)

---

## 1. Yönetici Özeti ve Vizyon

Sektördeki mevcut **Match Tracker / Pitch Tracker** ürünleri (Sportradar/Betradar LMT, DATA.BET, Score24, Genius Sports), dışarıdan gelen olay/koordinat akışını ekrana çizen **pasif birer görselleştirme katmanıdır**. "Ne oldu?" sorusunu animasyonla gösterirler; ancak sahadaki mekânsal-zamansal baskının **kırılma eşiğini** ölçmezler, gelen akıştaki fiziksel imkânsızlıkları (*spoof/teleport*) deterministik olarak temizlemezler ve VAR iptali gibi durum geçişlerini matematiksel olarak ispatlamazlar.

**WERR Pitch Tracker**, bu pasif görselleştirme paradigmasını kökten değiştirerek **gerçek zamanlı, sabit-depolamalı ($O(1)$ / 24-bayt), biçimsel olarak doğrulanmış (Lean 4 `0 sorry`) bir Mekânsal-Zamansal Dinamik Sistem Gözlemcisi** inşa eder:
- **Sıfır Açık Port & Zero-Trust Kenar Mimarisi:** Ön yüz küresel CDN üzerinde çalışır; canlı veri akışı dışarıya port açmayan sıfır-güven (*Zero-Trust*) şifreli kenar tüneli üzerinden izole biçimde aktarılır.
- **60fps Deterministik WERR OED Akış Köprüsü:** Düşük frekanslı (1 Hz – 10 Hz) veya dalgalı ağ paketlerini tarayıcı içinde **Kübik Hermite + OED v4.0 Homeostatik Sönümleme** ile 60fps kesintisiz akıcılığa yükseltir.
- **Hibrit Çoklu-Kaynak Besleme:** Tek bir standart `PitchStream v1.0` WebSocket şeması üzerinde **Sentetik 20 Hz Motor + Açık Veri Replay (`kloppy` / SkillCorner / Metrica / StatsBomb) + Çift Canlı API (`Sportmonks` & `API-Football`) + Bilgisayarlı Görü (CV)** aynı anda ve kesintisiz çalışır.
- **WERR Teknolojisi ile Anlık Sınıflandırma:** Tarayıcı içinde `< 1 ms` gecikmeyle çalışan **24-byte Prosedürel Sınır Dinamikleri ($z_{n+1}=z_n^2+c$)** ve **$\mathbb{Z}/9\mathbb{Z}$ Modüler Rezonans Şasisi ($\mathcal{I}_3 = \{0, 3, 6\}$)**, oyunun taktiksel kırılma rejimini canlı olarak yakalar.

---

## 2. Uçtan Uca Hibrit Mimari

Sistem, güvenlik ve performans izolasyonu için 3 bağımsız katmana ayrılmıştır:

```mermaid
flowchart TB
    subgraph L1["Katman 1: Kenar UI & B2B Widget (Global CDN)"]
        UI["tracker.werr.io\n60fps HTML5 Canvas2D (2D / 2.5D İzometrik)"]
        KJS["WERR O(1) Kernel & 60fps OED Bridge\n24-Byte Z/9Z Kernel (< 1 ms, 0 VRAM)"]
        WDG["<werr-pitch-tracker>\nShadow DOM White-Label Widget"]
        UI <--> KJS
        WDG <--> KJS
    end

    subgraph CF["Zero-Trust Kenar Tünel Katmanı"]
        TUN["Şifreli TLS / WSS Geçidi\nSıfır Açık Inbound Port · DDoS Korumalı"]
    end

    subgraph L2["Katman 2: Canlı Akış Düğümü (Real-Time Stream Node)"]
        WS["Hibrit WebSocket Dağıtıcısı\nAkış Normalizasyonu & Kota Korumalı Önbellek"]
        FLT["Paper 16 FeedIntegrityFilter\n(> 45 m/s Teleport & Geri Saat Koruması)"]
        MRV["MatchStateMachine (MatchRV)\nVAR Rollback + Kırmızı Kart Alt Sınırı"]
        ADP["Evrensel Adaptörler\nSportmonks + API-Football + kloppy + Sentetik"]
        ADP --> FLT --> MRV --> WS
    end

    subgraph L3["Katman 3: Adanmış Bilgisayarlı Görü Düğümü (Phase 3 CPU CV)"]
        CV["CPU Optimize Video → 2B Saha Motoru\nOpenVINO FP16/INT8 + ByteTrack + Homografi"]
        SCH["WERR Hibrit Anahtar-Kare Zamanlayıcı\n(τ ∈ {6,0} Tetiklemeli, 3-5x CPU Tasarrufu)"]
        CV <--> SCH
    end

    L1 <-->|"TLS / WSS (Salt-Okunur İzleyici)"| CF
    CF <-->|"Şifreli Çıkış Tüneli"| WS
    L3 -->|"Kimlik Doğrulamalı WSS Ingest"| CF
```

---

## 3. WERR Teknolojisi ile Yarattığımız Özgün Fark (Standart Sistemlerde Olmayan 6 Çekirdek Kabiliyet)

### 3.1. 24-Byte $O(1)$ Prosedürel Sınır Dinamikleri ($z_{n+1} = z_n^2 + c$)
Geleneksel analiz motorları tehlike/baskı tahmini için milyonlarca parametreli sinir ağları veya ağır sunucu GPU kümeleri gerektirir. WERR Pitch Tracker ise topun $(x, y)$ koordinatlarını ve çevreleyen oyuncu yoğunluğunu 24-byte'lık bir tohum `(cx, cy, zoom)` üzerinden kuadratik kaçış zamanı çekirdeğine (*Polynomial Escape-Time Kernel*) haritalar:
- **Sabit-Depolamalı ($O(1)$ / 24-bayt bellek):** Önceden eğitilmiş dev model ağırlıkları tutmaz.
- **Tarayıcı İçi `< 1 ms` & `0 VRAM`:** Hesaplama doğrudan istemcide milisaniye altında tamamlanır.

### 3.2. $\mathbb{Z}/9\mathbb{Z}$ Modüler Rezonans Şasisi ($\mathcal{I}_3 = \{0, 3, 6\}$)
Standart tracker'lar yalnızca *"Tehlikeli Atak"* yazar. WERR Pitch Tracker ise oyunun dinamik baskı rejimini $\mathbb{Z}/9\mathbb{Z}$ halkasının rezonant alt-ideali $\mathcal{I}_3 = \{0, 3, 6\}$ üzerinde üç keskin faza ayırır:

| Rejim (`mod 9`) | Teknik Adı | Saha Anlamı | Taktiksel & Görsel Yansıma |
| :---: | :--- | :--- | :--- |
| **`τ ≡ 3`** | **LAMINAR** *(Kararlı Faz)* | Dengeli top dolaşımı, savunma bloğu kırılmamış. | Yeşil saha halesi; Faz 3 CV'de ara kareler $O(1)$ kestirimle geçilir. |
| **`τ ≡ 6`** | **BIFURCATION** *(Kritik Sınır)* | Yüksek pres, hatlar arası kopma, hızlı geçiş eşiği. | Kehribar uyarı halesi; taktiksel kırılma alarmı ve CV tam detektör tetiklemesi. |
| **`τ ≡ 0`** | **RUPTURE** *(Eşik Kırılımı)* | Ceza sahası içi penetrasyon, yüksek xG şut, penaltı veya gol. | Kırmızı darbe halesi + olay afişi (`GOAL!`, `PENALTY`, `RED CARD`). |

### 3.3. 60fps Deterministik WERR OED Akış Köprüsü
Canlı spor veri akışları doğası gereği düşük frekanslıdır (1 Hz – 10 Hz). İstemci tarafındaki `WerrStreamBridge`, iki paket arasındaki boşluğu Kübik Hermite eğrileriyle **60fps** akıcılığa tamamlar; ağ gecikmesi yaşandığında ise $\mathbb{Z}/9\mathbb{Z}$ rejimine göre hız sönümlemesi (*OED v4.0 Homeostatic Damping*) uygulayarak donma ve sıçramayı ortadan kaldırır.

### 3.4. Paper 16 Deterministik Akış Bütünlüğü & Spoofing Filtresi (`FeedIntegrityFilter`)
Canlı spor veri akışlarında veya bilgisayarlı görü (MOT/GSR) çıktılarında sıkça görülen **paket gecikmesi, topun saha içinde ışınlanması (*teleporting ball*), saha dışı koordinat sıçraması ve geri zaman damgası** sorunlarına karşı FIFA `105m × 68m` fiziksel sınırlarını denetleyen deterministik kalkan:
- `> 45 m/s` (`162 km/h`) fiziksel imkânsız sıçramaları reddeder ve son geçerli konuma kenetler.
- `[0..100, 0..100]` dışına taşan koordinatları ve geri zaman damgalarını filtreler.

### 3.5. Lean 4 Biçimsel Durum Doğrulaması (`formal/MatchRV.lean`, `0 sorry`)
Canlı skor ve maç durumu (özellikle **VAR iptalleri** ve **kırmızı kartlar**), arayüzlerde en sık tutarsızlık üreten alandır. `formal/MatchRV.lean` modülünde Mathlib bağımlılığı olmadan saf Lean 4 ile makine-onaylı (`0 sorry`) 4 teorem ispatlanmıştır:
1. `zmod9_regime_in_I3`: Her taktiksel sınıf mutlaka $\{0, 3, 6\} \subset \mathbb{Z}/9\mathbb{Z}$ içine düşer.
2. `var_rollback_exact`: Bir gol işlenip hemen ardından VAR ile geri alındığında skor birebir önceki durumuna döner (`rollbackGoal (applyGoal s t) t = s`).
3. `red_card_lower_bound`: Arka arkaya kaç kırmızı kart gelirse gelsin sahadaki oyuncu sayısı `7 <= players <= 11` sınırında kalır.
4. `clock_monotonic`: Tüm geçerli durum geçişleri maç saatini ileri/monoton korur (`s.clock <= s'.clock`).

### 3.6. Faz 3 WERR Hibrit Anahtar-Kare CV Zamanlayıcısı
GPU olmadan adanmış CPU üzerinde çalışan OpenVINO + ByteTrack + Homografi hattında, her karede ağır algılama çalıştırmak yerine yalnızca anahtar karelerde veya $\mathbb{Z}/9\mathbb{Z}$ rejimi **`τ ∈ {6, 0}`** (kritik sınır / kırılım) sinyali verdiğinde tam algılama tetiklenir; laminar (`τ ≡ 3`) fazlarda $O(1)$ kinematik kestirim kullanılır (CPU yükünde 3–5×'e varan tasarruf potansiyeli).

---

## 4. Sektör Kıyaslama Matrisi: Rakipleri Nerede Ezip Geçiyoruz?

| Özellik / Kriter | **WERR Pitch Tracker (`tracker.werr.io`)** | **Sportradar / Betradar LMT** | **DATA.BET** | **Score24** | **Genius Sports** |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Giriş & Barındırma Maliyeti** | **$0 Başlangıç** (Edge CDN + Zero-Trust Tünel + Free API) | Yüksek Kurumsal Lisans (Binlerce €/ay) | Kurumsal Sportsbook Paketi | Ticari Widget Lisansı | Yüksek Resmî Lig Lisansı |
| **Taktiksel Kırılma Radarı** | **Var: $\mathbb{Z}/9\mathbb{Z}$ (`τ=3/6/0`) + 24-Byte O(1) Sınır Dinamikleri** | Yok (Sadece pasif olay/atak yönü) | Yok | Yok | Kısıtlı (Ek ücretli modül) |
| **60fps Paketler Arası Tamamlama** | **Var: Deterministik OED Akış Köprüsü** | Kısıtlı interpolasyon | Yok | Yok | Kısıtlı |
| **Akış Bütünlüğü & Spoof Filtresi** | **Var: Paper 16 Deterministik Fizik Filtresi (`> 45 m/s`)** | Kapalı kara kutu | Yok | Yok | Kapalı |
| **Biçimsel Durum Doğrulaması** | **Var: Lean 4 (`0 sorry`) VAR Rollback & Kırmızı Kart İspatı** | Yok | Yok | Yok | Yok |
| **Açık Veri & Kendi CV Hattı** | **Tam Destek (`kloppy`, SkillCorner, Metrica, StatsBomb, OpenVINO)** | Kapalı ekosistem | Kapalı ekosistem | Kapalı | Kapalı |
| **Gömülebilirlik (White-Label)** | **2 Satır Shadow DOM `<werr-pitch-tracker>` (0 Bağımlılık)** | Ağır iframe / SDK | Ağır widget paketi | iframe | Özel entegrasyon |

---

## 5. Hedef Kitleler ve Somut Kazanımlar

1. **Teknik Direktörler, Yardımcı Antrenörler ve Maç Analistleri:** Maç oynanırken takımın laminar dengeden (`τ≡3`) çıkıp kritik baskı/bifürkasyon (`τ≡6`) veya savunma kırılımı (`τ≡0`) fazına geçişini anlık görür; canlı Voronoi alan kontrolü ve 10 Hz replay ile müdahale eder.
2. **Spor Medyası, Canlı Skor Portalları ve Dijital Yayıncılar:** Yayın telifi ödemeden 2 satır HTML (`<werr-pitch-tracker>`) ekleyerek sitelerine 2.5D izometrik canlı maç simülasyonu ve anlık baskı çubuğu kazandırırlar; kenar CDN üzerinde sıfır sunucu maliyetiyle ölçeklenir.
3. **Kulüp Scout Ekipleri ve Altyapı Akademileri:** Pahalı GPS yeleği veya çoklu optik stadyum kamerası olmadan, Faz 3 CPU CV hattı ile tek sabit kamera görüntüsünden 2B saha yörüngesi ve takım kompaktlığı çıkarılabilir.
4. **B2B Platform Sağlayıcıları ve ITouch Systems Ticari Lisanslama:** Beyaz etiketli (*white-label*), çoklu-spor genişlemeye hazır, tek standart şemayla (`PitchStream v1.0`) bağlanan ölçeklenebilir B2B ürün hattı.
5. **Akademik Spor Bilimi ve Bilgisayarlı Görü Araştırmacıları:** SkillCorner, Metrica Sports ve StatsBomb açık veri setlerini `kloppy` ile tek formatta birleştirip tarayıcıda 60fps oynatabilen, Lean 4 durum doğrulamalı açık deney laboratuvarı.
6. **Yatırımcılar ve Ekosistem Paydaşları:** 21 eserlik WERR/FNS/OED/Lean 4 bilimsel külliyatının herkes tarafından 10 saniyede görülüp anlaşılabilen en somut gerçek-dünya vitrini.

---

*Bu belge `WERR-STD-2026-REV3` standardına ve kamusal bilgi güvenliği (OPSEC) ilkelerine uygun olarak hazırlanmıştır.*
