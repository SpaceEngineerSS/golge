# TIKE kiti (Linux taşıması): ne yapılacak

> **Not (2026-12-29).** Aşağıdaki bölümler kampanya 4-20 içindir ve yazıldıkları günün kaydıdır; kampanya 21-28 için talimat değildir. `<veri klasörü>/tike-kit/` klasörü artık yok. Kampanya 21-28 `configs/exploratory.toml` içinde tanımlı ama hiçbir yıldız çekilmedi. Nerede çalışacakları (TIKE ya da Google Colab) küçük bir denemeden sonra kararlaştırılacak; yeni talimat o zaman yazılacak ([kampanya planı](../reports/p4-campaign-plan.md)).

**Hiçbir kampanya siz söylemeden başlamaz.** Aşağıdaki 1. ve 2. adımlar yalnızca kurar ve eşdeğerliği denetler. Kampanya 4'ü başlatan komut 4. adımdadır; onu MAST yardım masasının yanıtından ve eşdeğerlik denetimi geçtikten sonra siz çalıştırırsınız.

Bu klasördeki dosyalar (`<veri klasörü>/tike-kit/`):

| Dosya | Ne |
|---|---|
| `golge-code.tar.gz` | Kod: `linux-port` dalının arşivi (veri yok, `.git` yok), içinde commit dosyası (`ARCHIVE_COMMIT`). Hangi commit: `SURUM.txt` |
| `golge-data.tar.gz` | Kodla birlikte taşınması gereken veri (yaklaşık 135 MB): bazlar, baz kararları, bilinen nesne tabloları, ayrılmış yıldız listeleri, eşdeğerlik referansı |
| `golge-data.files.txt` | Veri arşivindeki dosyaların tam listesi |
| `TIKE-TALIMAT.md` | Bu dosya |
| `golge-main.tar.gz` | Sabahki sonda kitinin arşivi; artık gerekmez |

## 0. Yükleme

JupyterLab'de dosya gezgini **ev dizinindeyken** yukarı ok ("Upload Files") ile iki arşivi yükleyin: `golge-code.tar.gz` ve `golge-data.tar.gz`. (AppData gizlidir: dosya seçme penceresinin adres çubuğuna yukarıdaki klasör yolunu yapıştırın.)

## 1. Kurulum (tek komut)

Terminalde (File > New > Terminal):

```bash
mkdir -p ~/golge-port && tar -xzf ~/golge-code.tar.gz -C ~/golge-port && GOLGE_ALLOW_BRANCH=linux-port bash ~/golge-port/scripts/linux_install.sh ~/golge-data.tar.gz
```

- Ne yapar: makine ayar dosyasını yazar (`~/.config/golge/env`), kilitli Python ortamını kurar (`uv sync --frozen --python 3.12 --python-preference only-managed`), veri arşivini `~/golge-data` altına açar. Birkaç dakika sürer. **Hiçbir şeyi başlatmaz.**
- Sonunda "installed. Nothing was started." yazmalı; bir üst satırda veri dizininin boş alanı görünür.
- `GOLGE_ALLOW_BRANCH=linux-port`: arşiv `main` dalından değil, henüz birleştirilmemiş `linux-port` dalından. Bu ifade, izleyicinin raporları bu daldan yazmasına sizin izin verdiğinizi kaydeder.
- Veriyi başka yere koymak isterseniz komutun başına `GOLGE_DATA_DIR=/yol` ekleyin (ilk çalıştırmadan önce). Ev dizini NFS üzerinde ve kalıcıdır; kök disk geçicidir, sunucu kapanınca silinir.

## 2. Eşdeğerlik denetimi (tek komut)

```bash
bash ~/golge-port/scripts/p3_platform_equivalence.sh
```

- Ne yapar: kampanya 2'den sabitlenmiş 10 yıldızın ışık eğrilerini indirir, kampanya aramasıyla arar ve TCE tablolarını Windows sonuçlarıyla sütun sütun karşılaştırır. Yaklaşık 1-3 dakika. Yarıda kesilirse aynı komut kaldığı yerden sürer.
- Son satırlar: `VERDICT: EQUIVALENT ...` (çıkış 0), `NOT EQUIVALENT ...` (1) ya da `NOT VALID ...` (2).
- Rapor: `~/golge-data/campaigns/equivalence/equivalence_report.txt`. **Sonuç ne olursa olsun bu dosyayı indirip bana verin.**
- Bu bilgisayardaki öz-sınama: aynı 10 yıldız burada yeniden arandığında bütün sütunlar referansla birebir aynı çıktı (fark 0). Linux'ta küçük yuvarlama farkları beklenir; sınırlar `configs/equivalence.toml` içinde önceden yazılıdır.

## 3. İsteğe bağlı: zincirin kuru denemesi (hiçbir şey çalıştırmaz)

```bash
bash ~/golge-port/scripts/p3_campaign_foreground.sh 4
```

`GOLGE_QUEUE_ENABLED=1` **olmadan** çalıştırıldığında zincir yalnızca kendi kopyasını kurar, öncelik ve ortamı sınar ve "not run (the queue is disabled ...)" satırıyla çıkar (bir dakikadan kısa). Kabuk katmanının Linux'ta çalıştığını böyle görürsünüz. Çıktıyı bana verirseniz kampanyadan önce bakarım.

## 4. Kampanya 4: başlatma ve ilerleme (siz karar verince)

Kampanya 4, maliyet terimli yeni sıralamanın ilk alanıdır: (120°, +75°), merkezinde 8 QLP sektörü (20, 26, 40, 47, 53, 60, 73, 74; ikisi 30 dakikalık kadansta), yaklaşık 2.000 yıldız, 4 işçi. Kurallar kampanya 2 ile aynıdır; her çıktı "exploratory, validation incomplete" etiketlidir.

**Neden defter:** TIKE, son tarayıcı etkinliğinden yaklaşık 30 dakika sonra sunucuyu kapatıyor ve ayrık (`nohup`) iş de onunla birlikte ölüyor. Bu yüzden zincir ayrık değil, **defterin çekirdeği üzerinden ön planda** çalışır: çekirdek kampanyanın gerçek işiyle meşguldür. Canlı tutma ya da sahte etkinlik üreten hiçbir şey yoktur; hücre çıktısı yalnızca zincirin, adımların ve izleyicinin kendi günlük satırlarıdır, bir adım bir saat sessizse çıktı da bir saat sessiz kalır.

**Başlatma:** JupyterLab dosya gezgininde `golge-port/notebooks/tike_run.ipynb` defterini açın ve **tek hücresini çalıştırın** (Shift+Enter). Hücreyi çalıştırmak başlatma kararınızdır (`GOLGE_QUEUE_ENABLED=1` değerini hücre verir). Sekmeyi açık bırakın.

**İlerleme** (ayrı bir terminalde; hücre çıktısı da canlı akar):

```bash
bash ~/golge-port/scripts/p3_campaign_progress.sh 4
```

- **Sunucu yine de kapanırsa** (meşgul çekirdeğin TIKE'ın boşta kuralında etkinlik sayılıp sayılmadığı burada doğrulanamadı): giriş yapın, defteri açın, **aynı hücreyi yeniden çalıştırın**. Biten adımlar atlanır, yarıda kalan adım kendi kayıtlarından sürer, eski sunucunun kilidi nedeni günlüğe yazılarak kenara alınır. Hiçbir şey kendiliğinden başlamaz. Hücreyi fazladan çalıştırmak zararsızdır: çalışan bir zinciri ikinci kez başlatmaz, yalnızca günlüğünü izler.
- **Adımlar:** hedef seçimi (eksik sektör indeksleri kurulur), indirme, bazlar (8 ya da daha çok CCD-sektör), arama, sonra izleyici ilk bakış raporunu ve triyajı `~/golge-data/previews/campaign-4/` altına yazar. Hücre bittiğinde son satırı `exit status 0` olmalı.
- **4 işçi:** kapsayıcının belleğinde en az 8 GiB boşken 4, 3 GiB'ın altında 2 (ayar dosyasındaki `GOLGE_CHAIN_NIGHT=1`).
- **Durdurmak için:** çekirdeği kesin (kare "interrupt" düğmesi). Çalışan adım sonlandırılır; hücreyi yeniden çalıştırmak kaldığı yerden sürdürür.
- **Bittiğinde** `~/golge-data/previews/campaign-4/` klasörünü ve `~/golge-data/runs/p3_campaign4_chain.log` dosyasını indirin; sağ kalanların okumalarını burada yaparım.
- **Kullanmayın:** `scripts/p3_campaign_continue.sh` ayrık başlatır; TIKE'da sunucuyla birlikte ölür. Bu bilgisayar içindir.

## 5. Kod güncellemesi (2026-12-11): yeni triyaj sütunları, yeniden triyaj, defterde kampanya sorusu

Yüklenecek dosya `golge-code.tar.gz` (commit `3d8d536`; `SURUM.txt` içinde yazar). `golge-data.tar.gz` de yenilendi ama yalnızca 5c adımı için gerekir. Kod arşivini ev dizinine yükleyin, sonra terminalde:

```bash
tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

Hiçbir şey başlatmaz; ayar dosyanız ve verileriniz olduğu gibi kalır.

### 5a. Kampanya 4, 5 ve 6'yı yeniden triyajdan geçirme (arama yapılmaz, kampanya başına dakikalar)

```bash
for n in 4 5 6; do bash ~/golge-port/scripts/p3_campaign_retriage.sh $n; done
```

- Ne yapar: her kampanyanın **var olan** arama çıktılarından ilk bakışı ve triyajı yeniden yazar. Raporlar `~/golge-data/previews/campaign-<N>@<commit>/` altına gider; ilk raporlarınızın (`previews/campaign-<N>/`) **üzerine yazmaz**, o klasör zaten varsa durur. Bu bilgisayarda kampanya 2 (7.506 yükseltilmiş TCE) 12 dakika sürdü.
- Yeni sütunlar `triage/triage_tces.csv` içinde: arka plan sapması (`background_excursion_sigma`), olay sonrası aşım (`overshoot_ratio`), bitişik parlama (`adjacent_spike_ratio`, `adjacent_spike_product`), aynı-anda fazlalığı (`same_time_sigma`), olayın sektöründe baz durumu (`event_basis_state`, `event_no_basis`), yörünge başından gün (`orbit_days_from_start`). Hangi kuralların yürürlükte olduğu `triage/triage.md` içindeki tabloda yazar; yürürlükte olmayanların neyi işaretleyeceği `proposed_reasons` sütunundadır.
- **Yürürlüğe giren yeni kurallar** (enjeksiyon ölçümünde sınırın altında kalanlar): olay sonrası aşım, olayın bitişiğinde parlama, beklenen sayı 12,8'in üstündeyken aynı-anda fazlalığı. **Yürürlüğe girmeyenler:** arka plan sapması (enjekte geçişlerin %4,6'sını siliyordu; sütunları duruyor) ve bazsız sektör (bayrak olarak kalıyor). Kampanya 4-6'nın TCE tabloları eski aramadan olduğu gibi okunur; arama yinelenmez.
- **Bana geri getirmeniz gerekenler** (küçük dosyalar; kuralların on iki okumanızı yakalayıp yakalamadığını ancak bunlarla görebilirim): her kampanya için `previews/campaign-<N>@<commit>/triage/triage_tces.csv`, `triage.json`, `triage.md` ve `survivors/` klasörü; ayrıca ilk raporlarınızdaki `previews/campaign-<N>/triage/triage_tces.csv` ve elle yazdığınız okumalar.

### 5b. Defter artık kampanya numarasını soruyor

`notebooks/tike_run.ipynb` hücresini çalıştırınca "Campaign number:" diye sorar; numarayı yazıp Enter'a basın. Dosyayı düzenlemek gerekmez.

### 5c. İsteğe bağlı: eşdeğerlik denetimini yeni kodla yinelemek

Arama kodunda bir değişiklik var (örneklenmemiş rampalı olaylarda T0 hatası artık "eksik" sayılıyor), bu yüzden referans paketi yenilendi (`equivalence/reference-20261211`). Yinelemek isterseniz `golge-data.tar.gz` dosyasını da yeniden yükleyip kurulum komutunu veri arşiviyle çalıştırın (var olan dosyalarınızın üzerine yazmaz, yalnızca yeni referansı ekler), sonra:

```bash
bash ~/golge-port/scripts/linux_install.sh ~/golge-data.tar.gz && bash ~/golge-port/scripts/p3_platform_equivalence.sh
```

Rapor: `~/golge-data/campaigns/equivalence-20261211/equivalence_report.txt`. Yeni kampanya başlatmayacaksanız bu adım bekleyebilir.

## 6. Kampanya 7-11: tek seferde, gözetimsiz (2026-12-12, kod `bd55f79`)

Yüklenecek tek dosya `golge-code.tar.gz`. Ev dizinine yükleyin, sonra terminalde:

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

Hiçbir şey başlatmaz. Kurulum defteri salt-okunur yapar; defterde düzenlenecek hiçbir şey yoktur.

**Başlamadan önce boş alana bakın:**

```bash
bash ~/golge-port/scripts/p3_campaign_status.sh
```

İlk satır boş alanı yazar. Beş kampanyanın tabloları en çok yaklaşık 13 GB ekler; ham dosyalar 20 GB sınırında kalır (eskiler kendiliğinden atılır). Boş alan 25 GiB'nin altındaysa kampanya başlamaz ("not started").

**Başlatma:** `notebooks/tike_run.ipynb` defterini açın, hücreyi çalıştırın. "Campaigns [7 8 9 10 11]:" diye sorar; **yalnızca Enter'a basın.** Başka bir liste isterseniz yazın (`7-11`, `9 10`, `4`).

- Kampanyalar sırayla çalışır; her birinin kendi zinciri, ilk bakışı ve triyajı vardır.
- Bir kampanya başarısız olursa günlüğe yazılır ("NOT FINISHED") ve sıradaki başlar.
- Sunucu kapanırsa: defteri açıp hücreyi yeniden çalıştırın, Enter. Bitenler atlanır, yarım kalan kaldığı yerden sürer.
- Durdurmak için çekirdeği kesin (kare düğme): çalışan kampanya durur, yenisi başlamaz.
- Bu liste `bd55f79` koduyla başlar ve yalnızca onunla sürer. Arada başka bir kod arşivi kurarsanız seri "REFUSED" der; bilerek sürdürmek için terminalde `GOLGE_SERIES_NEW_CODE=1 bash ~/golge-port/scripts/p3_campaign_series.sh 7-11`.
- Beklenen süre: kampanya 4-6'ya bakarak toplam yaklaşık 20 saat (kestirim).

**İlerleme, kampanya başına bir satır:**

```bash
bash ~/golge-port/scripts/p3_campaign_status.sh
```

Tek kampanyanın ayrıntısı: `bash ~/golge-port/scripts/p3_campaign_progress.sh 7`. Serinin günlüğü: `~/golge-data/runs/p3_campaign_series.log`.

**Alanlar** (ayrıntı: `docs/reports/p3-campaign-queue-fields.md`): 7 = (210, +45), 8 = (150, +60), 9 = (330, +30), 10 = (90, +60), 11 = (120, +60); kenar halkasıyla 7, 9, 5, 5 ve 4 sektör. Kampanya 7 ve 10'da 2.000'den az yıldız çıkabilir.

### 6a. İsteğe bağlı ama önerilir: başlamadan önce eşdeğerlik denetimi

Bu seri, kampanya 4-6'dan farklı bir arama sürümüyle aranacak (T0 hatası değişikliği) ve o sürüm Linux'ta hiç denetlenmedi. Yaklaşık 10 dakika sürer; `golge-data.tar.gz` dosyasını da yüklemeniz gerekir (5c adımı). "EQUIVALENT" çıkmazsa seriyi başlatmayın, raporu bana verin.

### 6b. Geri getirilecek dosyalar (bekleyebilir; seriden önce gerekmez)

Tek komut, tek dosya (`~/golge-geri.tar.gz`); yalnızca okur:

```bash
bash ~/golge-port/scripts/tike_pack_back.sh
```

İçine girenler: kampanya 4-6'nın ilk ve yeniden triyaj tabloları, eşdeğerlik raporu ile on yıldızın `detections` ve `periodic` tabloları, TIKE'da verilen baz kararlarının özetleri, zincir ve seri günlükleri. Seri bittikten sonra bir kez çalıştırmanız yeterli; o zaman 7-11'in günlükleri de girer (7-11'in triyaj tabloları girmez, onları ayrıca isterim).

## 7. İkinci bakış: triyajın elediği, ikinci ürünün de gördüğü olaylar (2026-12-17, kod `4df7ab5`)

Yüklenecek tek dosya `golge-code.tar.gz`. Arama yapılmaz, triyaj yeniden çalışmaz, hiçbir kampanya dosyası ya da triyaj raporu değişmez. Yalnızca tablo okur ve şekil çizer; küçük bir sunucunun yetmesi gerekir (TIKE'da denenmedi).

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
bash ~/golge-port/scripts/p3_second_look.sh 4-11
```

- Beklenen süre: birkaç dakika; her kampanya şekil sınırına (40) dayanırsa en çok yaklaşık çeyrek saat. TIKE'da ölçülmedi.
- **Son satır** `### SECOND LOOK FINISHED ... Nothing is running any more: the server can be stopped.` olur; bir kampanya başarısız olsa da bu satır yazılır ve hangi kampanyaların yazılmadığını söyler. Bu satırı görünce sunucuyu durdurabilirsiniz.
- Listeler: `~/golge-data/previews/campaign-<N>@4df7ab5/second_look/` (`second_look.md`, `second_look.csv`, `figures/`). `second_look.md` içindeki tablonun son sütunu ("okuma") sizin için boş bırakılmıştır.
- Bir listede 40'tan fazla olay varsa çıktı satırında `CAP HIT`, özetin başında "Şekil sınırı aşıldı" yazar; tabloda hepsi durur, yalnızca ilk 40'ın şekli çizilir.
- Kampanya 4-6 için `campaign-<N>@3d8d536` triyaj tablosu, 7-11 için ilk raporun tablosu okunur. Tablo bulunamazsa o kampanya "NOT WRITTEN" der ve gereken komutu yazar; ötekiler sürer.
- Yeniden çalıştırmak zararsızdır: bitmiş bir liste üzerine yazılmaz (o kampanya "NOT WRITTEN ... holds a finished second look" der).
- Günlük: `~/golge-data/runs/p3_second_look.log`.

**Geri getirmek için** (tek dosya, `~/golge-geri.tar.gz`; öncekinin üzerine yazar, öncekinin içindekileri de kapsar):

```bash
bash ~/golge-port/scripts/tike_pack_back.sh
```

Artık ikinci bakış klasörlerini (tablolar ve şekiller) ve 7-11'in triyaj özetlerini de alır.

**Ölçüm** (`docs/reports/p3-second-look.md`): liste, triyajın elediği gezegen boyutlu enjekte geçişlerin yarısını (450'den 225) içeriyor; kampanya 1 ve 2'de 0 ve 3 gözlenmiş olay çıktı. Enjekte geçiş ikinci ürüne de konduğu için yarı oranı bir üst sınırdır. Listede olmak bir olayın gerçek olduğunu söylemez.

## 8. Kampanya 12-20: beşerli partiler (2026-12-17, kod `fd40e0f`)

Yüklenecek tek dosya `golge-code.tar.gz`; `golge-data.tar.gz` yeniden yüklenmez. Medium sunucu, 4 işçi (değişmedi).

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
GOLGE_STATUS_SIZES=campaigns bash ~/golge-port/scripts/p3_campaign_status.sh 12 13 14 15 16
```

**Başlatma:** `notebooks/tike_run.ipynb` hücresini çalıştırın. Artık kuyruğun bitmemiş ilk beş kampanyasını önerir: ilk seferde `Campaigns [12 13 14 15 16]:`, o parti bitince `[17 18 19 20]`. **Yalnızca Enter'a basın.**

- **Kuraldan dokuz alan geçti, on beş değil.** Kampanya 21-26 tanımlı değil. 17-20 ekliptik kuşağının içinde (+2,6, +16,6, +11,5, +9,2 derece); ikinci partiyi başlatıp başlatmamak sizin kararınız. Ayrıntı: `docs/reports/p3-campaign-queue-fields.md`.
- Her kampanyanın triyajından sonra ikinci bakışı kendiliğinden yazılır (`previews/campaign-<N>@fd40e0f/second_look/`). Orada bir hata günlüğe yazılır, seriyi durdurmaz.
- İndirme adımının parti satırları artık `(N s tables, M s eviction)` ile biter: sürenin nereye gittiği oradan okunur. Önbellek taraması hızlandırıldı; TIKE'da ölçülmedi.
- Parti bitince son satırlar durum özetidir; sunucuyu o zaman durdurabilirsiniz.
- Beklenen süre: 12-16 için 16 sektör (7-11'de 30 sektör 22 saat 26 dakika sürdü); kabaca yarısı ile üçte ikisi arası, kestirim.

**Durum ve boyutlar:**

```bash
bash ~/golge-port/scripts/p3_campaign_status.sh
```

Her kampanya satırının sonunda tablolarının ve raporlarının boyutu, en son satırda bütün veri dizininin boyutu yazar. Son satır ham önbelleği de saydığı için dakikalar sürebilir; `GOLGE_STATUS_SIZES=campaigns` onu, `GOLGE_STATUS_SIZES=0` bütün boyutları atlar. Önceki kampanyaların boyutu için: `bash ~/golge-port/scripts/p3_campaign_status.sh 4 5 6 7 8 9 10 11`.

**Kampanya 6, Sektör 42 (Hawthorn'un kullandığı sektör, yalnızca kenar halkasından girdi):**

```bash
bash ~/golge-port/scripts/p3_campaign_sector_tces.sh 6 42
```

Yalnızca triyaj tablosunu okur, hiçbir şey yazmaz; dört satır basar.

**Disk:** hiçbir şey silinmez. Öneri `docs/reports/p3-table-retention-proposal.md` içinde; onayınız olmadan uygulanmayacak.

**Geri getirme** (`bash ~/golge-port/scripts/tike_pack_back.sh`) artık her kampanyanın `fetch_log.parquet` dosyasını da alır; indirme adımındaki sürenin TIKE'daki gerçek dağılımı oradan çıkar.

## 9. Kod güncellemesi: yarım inen dosya, 503'te yeniden deneme; kampanya 15-20, örten çift adayları (2026-12-18, kod `3c9ee73`)

Yüklenecek tek dosya `golge-code.tar.gz`; `golge-data.tar.gz` yeniden yüklenmez. Medium sunucu, 4 işçi (değişmedi).

**Kurulumu hiçbir şey çalışmıyorken yapın.** Defter hücresi bir seri yürütüyorsa (kampanya 16 hâlâ sürüyorsa) bitmesini bekleyin: çalışan seri betiği `~/golge-port` içinden okunur, üzerine yazılırsa bozulabilir.

**Önce, isteğe bağlı (yalnızca okur, hiçbir şey yazmaz):** kampanya 15'i durduran yarım dosyanın adı. Adında TIC ve sektör yazar. NFS'de birkaç dakika sürebilir.

```bash
find ~/golge-data/cache/mast -name '*.fits' -size 213440c
```

**Kurulum:**

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
GOLGE_STATUS_SIZES=campaigns bash ~/golge-port/scripts/p3_campaign_status.sh 12 13 14 15 16 17 18 19 20
```

**Başlatma:** `notebooks/tike_run.ipynb` hücresini çalıştırın. Kuyruğun bitmemiş ilk beş kampanyasını önerir: 16 bittiyse `[15 17 18 19 20]`, bitmediyse `[15 16 17 18 19]`, sonra `[20]`. **Yalnızca Enter'a basın.** Bu yeni bir liste olduğu için yeni kodla başlar; `GOLGE_SERIES_NEW_CODE` gerekmez.

- **Kampanya 15** seçimini `fd40e0f` ile yapmıştı; indirmeden itibaren yeni kodla sürer. Arama kodu aynıdır.
- **Yarım dosya:** önbellekte başlıklarının bildirdiğinden kısa olan bir dosya silinir ve yeniden indirilir; günlükte `Removing cached <yol> (...)` satırı çıkar. İndirilen her FITS dosyası önbelleğe yazılmadan önce denetlenir; kısa gelirse en çok üç kez yeniden indirilir. Okunamayan bir dosya bir kez daha indirilip okunur.
- **Hâlâ kısa ya da okunamıyorsa** o yıldız `~/golge-data/campaigns/campaign-<N>/fetch_failed.parquet` dosyasına yazılır (TIC, dosya, hata) ve kampanya onsuz sürer: baz, arama ve bitiş denetimi onu saymaz. İndirme satırı `TIC <n>: recorded as failed: ...` der. Yeniden denemek için o satırı silin.
- **Hangi dosyaydı:** yeniden çalıştırmadan sonra

```bash
grep -a "Removing cached\|still not whole\|recorded as failed" ~/golge-data/runs/p3_campaign15_chain/c01_fetch.log
```

- **503 (kampanya 16):** betik boyutu, bayt aralıkları ve ürün sayfası istekleri artık 429/5xx ve bağlantı kopmalarında bekleyip yeniden dener (30 s'den başlayıp ikiye katlanarak en çok 20 dk; istek başına en çok 2 saat). Her deneme günlükte bir `WARNING ... failed (HTTP 503 ...); attempt n, retrying in s` satırıdır.
- **Kampanya 17-20** ekliptik kuşağının içinde; kararınızla çalıştırılıyor.
- **Sık ızgara:** kural gevşetilmeden 44 alan geçti, 28'i ekliptik kuşağının dışında. Bunlardan kampanya tanımlanmadı; seçim sizin (`docs/reports/p3-campaign-queue-fields.md`).
- **Önbellek temizliği** parti başına hâlâ 115-132 s sürer; bu kodda değişmedi (`docs/reports/p3-fetch-step-time.md`).
- Hiçbir şey silinmez. Saklama kuralı ve aynı-zaman fazlası kuralı için karar bekleniyor; uygulanmadı.
- **Örten çift adayları (yeni, ayrı rapor):** her kampanyanın ikinci bakışından sonra seri kendiliğinden yazar (`previews/campaign-<N>@3c9ee73/eb_candidates/`). Bitmiş kampanyalar için tek komut, aramaz, kampanya başına dakikalar; son satır "nothing is running any more" der:

```bash
bash ~/golge-port/scripts/p3_eb_candidates.sh 4-14
```

  Her alan için VizieR'in CfA aynasına bir VSX sorgusu yapar. Listedeki her olay, biri denetleyene kadar adaydır. Geri getirme (`tike_pack_back.sh`) bu klasörleri de alır. Ayrıntı: `docs/reports/p3-eb-candidates.md`.

## 10. Aday öncesi denetim (vetting) ve kampanya 20'nin örten çift raporu (2026-12-19, kod `ef08fcd`)

Yüklenecek tek dosya `golge-code.tar.gz`. **Kurulumu hiçbir şey çalışmıyorken yapın.**

**Kurulum:**

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

**Çalıştırma (sırayla; ikisi de arama yapmaz, kampanyalara ve triyaja dokunmaz):**

```bash
bash ~/golge-port/scripts/p3_vetting.sh 171516986 28245562 176968859
bash ~/golge-port/scripts/p3_eb_candidates.sh 17-20
```

- **Denetim** (`docs/reports/p3-vetting.md`, Bölüm A; sonuçlar görülmeden `3e4993e`'de kaydedildi): T1 pikseller ve ağırlık merkezi, T2 Gaia komşuları, T3 geçiş uyumu, T4 iki olay ve izin verilen dönemler (ikili olay), T5 iki açıklık (yalnızca TIC 176968859), T6 kataloglar; sonunda karar: "candidate", "not a candidate" ya da "TCE, vetting inconclusive".
- **Süre:** yıldız başına birkaç dakikadan yarım saate kadar (bu bilgisayarda deneme: 4 ve 9 dk). İnternet gerekir: MAST (ışık eğrisi, TESScut, TIC), Gaia (ESA), VizieR (CfA), SIMBAD (CfA, sonra IDIA). Yalnızca ücretsiz, açık veri.
- **Çıktı:** `~/golge-data/previews/vetting@ef08fcd/<TIC>/`: `vetting.md` (tek sayfa), `table.csv`, `figures/`, `neighbours.csv`, `periods.csv`, `catalogues.csv`, `vetting.json` (en son yazılır). Bitmiş bir yıldız yeniden yazılmaz. Kesikler `~/golge-data/cache/tesscut/` altında kalır.
- Bir yıldız başarısız olursa günlüğe yazılır ve sıradaki çalışır. Günlük: `~/golge-data/runs/p3_vetting.log`. Son satır "Nothing is running any more: the server can be stopped" der.
- **Örten çift raporu:** kampanya 20, `3c9ee73`'te boş listede çöktü; `e82f712`'de düzeldi. `17-20` dördünü de yeni kodla, eskilerinin yanına yazar; tabloda artık ekliptik enlemi (`ecl_lat_deg`) ve kuşak sütunu (`in_ecliptic_band`) var.
- **Geri getirme:** `bash ~/golge-port/scripts/tike_pack_back.sh` artık denetim klasörlerini de alır (ışık eğrileri hariç).
- Hiçbir çıktı bir gezegen adı vermez; her şey "exploratory, validation incomplete" etiketini taşır.

## 11. TIC 28245562 takibi (follow-up) (2026-12-19, kod `c2f18e5`)

Yüklenecek tek dosya `golge-code.tar.gz`. **Kurulumu hiçbir şey çalışmıyorken yapın.** Kurulum yeni bir paket ekler (`tess-point`); `linux_install.sh` onu `uv sync --frozen` ile kilitli sürümünden kurar.

**Kurulum:**

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

**Çalıştırma (arama yapmaz; kampanyalara, triyaja ve denetime dokunmaz):**

```bash
bash ~/golge-port/scripts/p3_followup.sh 28245562
```

- **Kurallar:** `docs/reports/p3-vetting.md`, Bölüm D. D1 ile D8, hiçbir sonuç görülmeden `6601895`'te kaydedildi. D9, kodun yaptığı seçimleri yazar; arşiv noktalarının kesimleri ve aykırı nokta kuralı deneme koşusundan sonra, isteğiniz üzerine eklendi.
- **Adımlar:**
  - F1: yıldızın bütün TESS ışık eğrileri (SPOC, TESS-SPOC, QLP, TGLC; HLSP olmayan sektörde TESScut) ve tess-point'in öngördüğü gelecek sektörler. Her birinde ikinci bir olay aranır.
  - F2: süre, yoğunluk ve örtülen zamanlardan izin verilen dönem aralıkları ve olasılık payları.
  - F3: SuperWASP, ZTF, ASAS-SN, Gaia DR3 ve DR4 epok fotometrisi, izin verilen dönemlerde katlanır.
  - F4: Sektör 85 kesitinde iki yıldızın PRF uyumu.
  - F5: iki yıldız için SIMBAD (CDS, CfA, IDIA), VSX, TESS EB kataloğu, Gaia DR3 değişkenlik ve çoklu yıldız tabloları.
  - F6: özet sayfası ve taslak ExoFOP satırı.
- **Süre:** yaklaşık 30 ile 40 dakika (bu bilgisayarda deneme: 35 dk; SIMBAD yanıt vermezken yeniden denemeler 10 dk kadar sürer). İnternet gerekir; yalnızca ücretsiz, açık veri. ATLAS kullanılmaz, çünkü hesap ister.
- **Çıktı:** `~/golge-data/previews/followup@c2f18e5/28245562/`:
  - `followup.md` (tek sayfa);
  - `ctoi_draft.txt` (yalnızca inceleme taslağı; **hiçbir şey gönderilmez**);
  - `sectors.csv`, `coverage.csv`, `events.csv`, `periods_allowed*.csv`, `archive_*.csv` (her noktanın kesim nedeni `archive_*_cuts.csv` içinde), `prf.csv`, `catalogues.csv`, `figures/`;
  - `followup.json` (en son yazılır).

  Bitmiş bir yıldız yeniden yazılmaz.
- **Günlük:** `~/golge-data/runs/p3_followup.log`. Son satır "Nothing is running any more: the server can be stopped" der.
- **Taslak satır üzerine:** ExoFOP yeni bir topluluk adayı için hakemli bir makale bağlantısı ister; bir TESS adayı için dönem gerekir, tek geçişte dönem yoktur. Doğrulama kapısı da geçmedi (CONVENTIONS). Taslak bu üç engeli dosyanın başında yazar.
- **Geri getirme:** `bash ~/golge-port/scripts/tike_pack_back.sh` takip klasörlerini de alır (ışık eğrileri hariç).
- Hiçbir çıktı bir gezegen adı vermez; her şey "exploratory, validation incomplete" etiketini taşır.

## 12. Makale için dosyaları toplama (2026-12-19, kod `8b5b873`)

Yüklenecek tek dosya `golge-code.tar.gz`. **Kurulumu hiçbir şey çalışmıyorken yapın.** Takip (bölüm 11) bittiyse bu kurulum onun yerine geçer; takibin çıktıları yerinde kalır.

**Kurulum:**

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

**Toplama (yalnızca okur; hiçbir şey aramaz, başlatmaz, silmez):**

```bash
bash ~/golge-port/scripts/tike_pack_paper.sh
```

- **Neyi alır:** Listesi `~/golge-port/paper/TIKE-FILES.md` dosyasındadır.
  - Her kampanyanın seçim ve yıldız tabloları, raporları, triyaj, ikinci bakış ve örten çift tabloları.
  - Hayatta kalanların, ikinci bakış olaylarının ve örten çift adaylarının ışık eğrileri ve arama çıktıları.
  - Denetim ve takip klasörlerinin tamamı.
  - Denetlenen üç yıldızın TESScut kesitleri (sektör başına yaklaşık 47 MB).
  - Bazı karar özetleri ve günlükler.
  - PNG dosyaları alınmaz.
- **Çıktı:** `~/golge-paper.tar.gz`. Yaklaşık birkaç yüz MB beklenir, çoğu kesitlerdir. Son satır arşivin boyutunu gösterir; "not found, left out" satırı varsa bana iletin.
- **Süre:** birkaç dakika.
- Arşivi indirip bu bilgisayara getirin; makale oradan kurulur.

## 13. TIC 28245562 takibini yeniden çalıştırma: şekillerin dizileri (2026-12-19, kod `28e6156`)

Yüklenecek tek dosya `golge-code.tar.gz`. **Kurulumu hiçbir şey çalışmıyorken yapın.** Yeni paket yok.

**Kurulum:**

```bash
chmod u+w ~/golge-port/notebooks/tike_run.ipynb 2>/dev/null; tar -xzf ~/golge-code.tar.gz -C ~/golge-port && bash ~/golge-port/scripts/linux_install.sh
```

**Çalıştırma (bölüm 11 ile aynı adımlar; arama yapmaz):**

```bash
bash ~/golge-port/scripts/p3_followup.sh 28245562
```

- **Ne değişti:** Kurallar ve adımlar aynı (Bölüm D). Takip artık şekillerin arkasındaki dizileri de `followup.json` yanına yazar:
  - `posterior_samples.parquet`: dönem dağılımının bütün örnekleri;
  - `period_grid.parquet`: dönem ızgarası; TESS'in ve her arşivin dışladığı, sınadığı ve olay bulduğu dönemler, katlanmış derinlik ve hatası;
  - `prf_images.fits`: PRF uyumunun olay dışı, olay içi ve fark görüntüleri, uyulan model ve kalıntılar;
  - `prf_bootstrap.parquet`: PRF paylarının bootstrap çekilişleri.
- **Çıktı:** yeni bir klasör, `~/golge-data/previews/followup@28e6156/28245562/`. Eski `followup@c2f18e5` klasörüne dokunulmaz.
- **Kapı:** kod artık arşivden kurulmuş bir kopyada da kapının durumunu hesaplar. Kapı yine reddedecektir, ama bu kez gerekçesi "geçen bir kapı kaydı yok" olmalı, "git checkout değil" değil. Son satırlardan birinde bu gerekçeyi görürsünüz.
- **Süre:** bölüm 11'deki gibi, yaklaşık 30 ile 40 dakika. İnternet gerekir.
- **Günlük:** `~/golge-data/runs/p3_followup.log`. Son satır "Nothing is running any more: the server can be stopped" der.

**Geri getirme (yalnızca okur):**

```bash
tar -czf ~/golge-followup-28e6156.tar.gz -C ~/golge-data/previews followup@28e6156
```

`~/golge-followup-28e6156.tar.gz` dosyasını indirip bu bilgisayara getirin; makalenin takip şekilleri o klasörden çizilir.

## Bilmeniz gerekenler

- **Linux'ta hiçbir şey denenmedi.** Burada Linux yok; kabuk katmanının Linux kolları ilk kez 1.-3. adımlarda çalışacak; defter ve ön plan betiği burada yalnızca sahte adımlarla sınandı. Bir hata olursa çıktıyı bana verin, kampanyayı başlatmayın.
- **Kit birleştirilmemiş daldan.** `linux-port` dalı `main` ile birleştirilmedi; birleştirme kararı sizin. İlk kitte arama kodu değişmemişti; `1c1300b` commit'inden itibaren tek bir değişiklik var (dejenere T0 hatası "eksik" yazılır, bkz. 5c). Kampanya 4-6 eski kodla, bundan sonra başlatılacak kampanyalar yeni kodla aranır.
- **TIKE'da verilen kararlar yalnızca orada.** Kampanya 4'ün kurduğu bazlar ve baz kararları `~/golge-data/campaigns/cotrend/` altındadır; bu bilgisayara geri kopyalanana kadar iki makine ayrışır.
- **Disk:** ham önbellek 20 GB sınırında tutulur, kampanya 4'ün tabloları 2-3 GiB beklenir. Ev dizininin boyutu sonda özetinde yoktu; kurulumun son satırındaki boş alana bakın.
- **Bilinmeyenler:** meşgul çekirdeğin sunucuyu açık tutup tutmadığı ve saatlerce süren bir işin kabul edilen kullanım olup olmadığı (MAST yardım masasının yanıtı), NFS üzerinde DuckDB manifest dosyasının davranışı (ilk sınaması eşdeğerlik denetimi).
- Ayrıntılar: `~/golge-port/docs/reports/p3-linux-port.md`.
