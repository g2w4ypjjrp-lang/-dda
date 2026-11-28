# Neon Light tasarım, sade menü ve kupon oluşturucu düzeltmeleri (2026-11-19)

Kullanıcı isteği: "Kupon oluşturmuyor; siteyi biraz kolaylaştır; tasarım açık ve neon olsun."

## 1. Kupon oluşturucu neden boş dönüyordu

Gerçek veride (football-data.org) üç neden üst üste geliyordu:

| Neden | Durum | Düzeltme |
|---|---|---|
| Hesabın paketi FREE | Kupon oluşturucu PRO/ELITE hakkı; FREE'de `plan_required` | `futbol.ps1 paket EPOSTA [PRO\|ELITE]` (ödemesiz, `mi-admin grant-plan`, denetime yazılır). Canlı ödeme (M-G5) açılmadı. |
| Yalnızca "Bugün / Yarın" | Ligler çoğunlukla hafta sonu oynar; hafta içi aday çıkmıyordu | `POST /v1/coupons/generate` yeni `days` alanı (1–7; varsayılan 1, geriye uyumlu). Web: Bugün / 3 gün / 7 gün, varsayılan 3 gün. |
| Güvenilirlik eşiği | Düşük risk ve Dengeli profiller yalnızca orta/yüksek güvenilirlikli tahminleri kullanır; gerçek modellerde güvenilirlik çoğunlukla düşük | Eşik **gevşetilmedi**. Hata mesajı sayılarla nedenini söylüyor (kaç maç tarandı, kaçı güvenilirlik yüzünden, kaçı olasılık bandı yüzünden elendi) ve öneri veriyor; web'de tek tıkla "Yüksek risk ile dene", "N−1 maçla dene", "7 günü tara". |

Web formu sadeleşti: piyasa seçimi "Gelişmiş" altına alındı (boş = tümü).

Testler (`api/tests/test_coupons_api.py`): neden dökümü ve öneri metni, boş aralıkta "maç yok", iki günlük
pencerenin ertesi günün maçlarını kapsaması, `days` üst sınırı (8 → 422).

## 2. Neon Light tasarımı

- **Tasarım:** Yeni varsayılan tasarım `neon-light`. Açık zemin üzerinde neon pembe (`away #ff2bd6`) ve camgöbeği (`home #00b8f0`) parıltı kullanılır.
- **Yazı renkleri:** Hepsi WCAG AA kontrast kapısından geçiyor (`design/contrast.py`). Vurgu rengi `#a00d8e`, beyaz üzerinde 7,1:1. Neon tonlar yalnızca süs olarak (parıltı, ışık lekeleri, başlık altı çizgi) kullanılır; metin rengi olarak kullanılmaz.
- **Şema:** Yeni gölge seçeneği `shadow: "neon"` eklendi (şema, web `ENUMS`/`SHADOWS`, `data-shadow` özniteliği ve CSS'te). Design Studio'da da seçilebilir.
- **Geçiş 0014:** Tasarım yayımlanmış v1 olarak eklenir. Varsayılan tasarım, **yalnızca** hâlâ ilk kurulum değeri `signature-black` ise `neon-light` yapılır. Yönetici panelden başka bir tasarım seçtiyse ya da kullanıcı kendi tasarımını seçtiyse bunlara dokunulmaz.
- **Geçiş doğrulaması:**
  - Eski kodla 0013'e kadar kurulan veritabanında 0014 tasarımı ekleyip varsayılanı değiştirdi; ikinci çalıştırma hiçbir şey yapmadı.
  - Yeni kurulumda tasarımı 0008 ekliyor, 0014 hiçbir şey yapmıyor.
  - Test, geçişteki sabit yapılandırmanın uygulamadaki varsayılanla aynı olduğunu ve kontrast kapısından geçtiğini doğruluyor.

## 3. Sadeleştirme

- **Ana menü:** Dört başlığa indi: Ana Sayfa · Tahminler · Kupon Oluştur · Başarı Oranı. Sanal Portföy, Paketler ve SSS alt bilgide.
- **Mobil:** Alt sekmeler aynı dört başlığı ve Giriş/Panelim'i gösterir.
- **Ana sayfa:** Ana düğmeler "Tahminleri gör" ve "Kupon oluştur".

## 4. Diğer

- `futbol.ps1 paket` komutu eklendi; kılavuz tablosu güncellendi.
- E2E testleri yeni menü adlarına ve 11 tasarıma göre güncellendi.

## 5. Sunucuda tema geçmemişti (düzeltildi)

Canlı sitede yeni menü gelmişti ama sayfa `data-design="signature-black"` ile çıkıyordu. Neden: Windows
başlatıcısı (`calistir.ps1`) web sürecine `MI_API_URL` vermiyordu. Bu yüzden sunucu tarafındaki tasarım
isteği varsayılan `127.0.0.1:8080` adresine gidiyor, ulaşamıyor ve yerleşik temaya sessizce düşüyordu.
Bu durum ilk kurulumdan beri vardı; yerleşik tema Signature Black olduğu için fark edilmemişti.

Düzeltmeler:
- `calistir.ps1` web sürecine `MI_API_URL=http://127.0.0.1:8081` verir.
- `next.config.ts`, derleme anındaki adresi (`MI_API_URL_BUILD`) yedek olarak koda gömer.
- `layout.tsx`, tasarımlar alınamazsa bunu günlüğe yazar.

Doğrulama: Paket `MI_API_URL` olmadan çalıştırıldı; sayfa `data-design="neon-light"` ile geldi.

## 6. "Bugüne maç vermiyor", "oranlar küçük", "site pasif" (2026-11-19)

Canlı veriye bakıldı (19 Kasım):
- Bugünkü 6 maçın hepsi Brezilya Serie A'daydı, gece oynandı ve bitti.
- Sıradaki maçlar: yarın 6 maç (3 tahmin yayımlandı), cumartesi 44 maç (40 yayımlandı), pazar 23 maç (22 yayımlandı).
- Ziyaretçi FREE pakette yalnızca 1X2 görüyordu. Futbolda 1X2 olasılıkları çoğunlukla %25–%60 arasındadır.

Yapılanlar:

- **`GET /v1/predictions/upcoming?days=1..7&limit=1..60`** (oturum isteğe bağlı):
  - Başlamamış maçların son yayımlanmış tahminlerini döndürür.
  - Her maç için **en olası seçimi** hesaplar. Hesap, aynı ortak skor dağılımından kesin olarak yapılır (`engine.strongest_pick`).
  - Seçim yalnızca paketin açtığı piyasalardan yapılır:
    - Herkese: 1X2 ve ondan türeyen çifte şans.
    - `predictions.markets` hakkıyla: ayrıca alt/üst (1,5–3,5) ve karşılıklı gol.
  - `next_match_day` alanı sıradaki maç gününü verir.
  - Güvenlik taramasında `OPTIONAL_USER` listesine eklendi.
- **Ana sayfa, "Sıradaki maçlar" bölümü:**
  - Kartlarda en olası seçim büyük yazıyla gösterilir (ör. "%77 · Çifte şans: 1X"); altında 1X2 çubuğu, güvenilirlik ve canlı geri sayım ("2 sa 59 dk sonra") bulunur.
  - Sıralama: "En yakın" ve "En güçlü".
  - Liste dakikada bir kendiliğinden yenilenir.
  - Bugün başlamamış maç kalmadıysa sıradaki maç günü yazılır.
- **Tahminler sayfası:** Bugün başlamamış maç kalmadıysa "Sıradaki maç günü: …" uyarısı ve tek tıkla o güne geçme düğmesi gösterilir.
- **Dürüstlük:** Yüzdeler modelin olasılığıdır, bahis oranı değildir; sayfada da yazılıdır. Oran verisi M-G2 onayına bağlıdır. Eşikler gevşetilmedi.
- **Tema garantisi:** API'ye ulaşılamazsa önce son başarılı yanıt, o da yoksa web'e gömülü Neon Light kullanılır (`FALLBACK_DESIGNS`, geçiş 0014 ile aynı). Zaman aşımı 8 sn. Tarayıcı çubuğu rengi açık temaya göre ayarlandı.

Testler: `test_coupons_api.py::test_upcoming_strongest_picks_respect_plan`. Bu test şunları doğrular:
- Anonim kullanıcıda yalnızca 1X2 ve çifte şans kullanılır.
- Ücretli pakette alt/üst ve karşılıklı gol de eklenir.
- En olası seçim, favorinin olasılığından düşük olamaz.
- Başlamış maç listelenmez.
- `days` üst sınırı aşılınca istek reddedilir.

## 7. Hedef kazançlı kupon (2026-11-28)

Kullanıcı isteği: "Yüksek oranlı maçlar ve banko maçlar; 50 TL'ye 1.000 TL verecek maçlar."

- **Kupon Merkezi'nde yeni sekme "Hedef kazanç" (varsayılan sekme):**
  - Sanal tutar ve hedef dönüş girilir; "5/10/20/50 kat" kısayolları vardır. 50 ₺ → 1.000 ₺ hedefi 20 kata karşılık gelir.
  - `POST /v1/coupons/generate` yeni alan alır: `target_odds` (1,5–1000).
  - Motor `build_target`, birleşik olasılığı 1/hedef olacak şekilde seçim yapar:
    - Maç sayısı, her seçim ≈ %70 olacak biçimde belirlenir (paketin maç sınırıyla).
    - Her maçta olasılığı gereken seçim başına olasılığa en yakın seçim alınır.
    - Güvenilirliği orta veya yüksek olan tahminler önce kullanılır.
  - Sonuçta model adil oranı, olası sanal dönüş ve **tutma olasılığı** gösterilir (ör. %5 = her 20 kupondan 1'i).
  - Gerçek bahis oranları kâr payı nedeniyle genellikle daha düşüktür; oran verisi bağlı değildir (M-G2).
- **Kupon kaydı:** Profil `target` olarak saklanır (geçiş 0015 profil denetimini genişletir). Kayıt yine değiştirilemez.
- **"Banko":** Ana sayfadaki "En güçlü" sıralaması modelin en yüksek olasılık verdiği seçimleri gösterir. Arayüz ayrıca "hiçbir maç kesin (banko) değildir" diye yazar. Kazanç garantisi verilmez.

Testler:
- `test_coupon_engine.py::test_target_odds_coupon_hits_requested_fair_odds`: hedef 5, 20 ve 50 kat için adil oran hedefin yarısı ile iki katı arasında; 20 kat için 9 seçim kullanılıyor ve her seçim %50'nin üstünde; paket sınırı uygulanıyor; geçersiz hedef reddediliyor.
- `test_coupons_api.py::test_target_odds_generate_and_save`: hedefle kupon üretilip `target` profiliyle kaydedilebiliyor.
