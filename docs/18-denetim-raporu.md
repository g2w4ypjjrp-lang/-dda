# Proje denetimi — son kod, gerçek veriyle (2026-12)

Kullanıcı isteği: "PROJE DENETİMİ – NESİNE AI FOOTBALL SYSTEM". Denetim **son yazılan kod** üzerinde yapıldı, canlı sitede değil. Kural şuydu: kodda olup çalışmayan özellik tamamlanmış sayılmaz; her iddia gerçek veriyle kanıtlanır.

Denetimin ardından kullanıcı iki şey istedi:
- "3.5 alt 1.5 üst gibi … istemiyorum, alternatif skor olmasın, bankoluk istiyorum".
- Denetimde bulunan hataların düzeltilmesi.

Bu değişiklikler §11'de. Rakamlar hem eski karar sürümü (v3) hem yeni sürüm (v4) için ayrı ayrı yazılmıştır.

## 0. Nasıl test edildi?

| Adım | Ne yapıldı |
|---|---|
| Gerçek veri | football-data.co.uk arşivi (herkese açık CSV). 7 lig × 5 sezon (2021/22–2025/26): Premier League, Championship, Bundesliga, Serie A, La Liga, Ligue 1, Süper Lig. Arşivde maç sonucu, ilk yarı skoru ve gerçek bahis şirketi oranları var: açılış, kapanış, Pinnacle ve piyasa ortalaması. |
| Eğitim | Her lig için yalnızca **15 Ocak 2026 öncesi** maçlarla, sitenin kendi eğitim kodu kullanıldı (`train_scope`, üretimdeki ayarlar). |
| Tekrar oynatma | 15 Ocak 2026'dan sezon sonuna kadar 3 günde bir şu döngü işletildi: maç verisi tazelenir, tahmin yazılır, maç oynanır, sonuç işlenir, maç sonrası inceleme yapılır, hafıza güncellenir. Kullanılan kod sitenin kendisidir: `predict_scope`, `settle`, `review_pending`, `memory.learn`. **Kodda değişiklik yapılmadı.** |
| Sızıntı kontrolü | (1) Model test maçlarını eğitimde görmedi; tekrar oynatma sırasında yeniden eğitilmedi. (2) Özellikler "o güne kadar bilinen" veriden hesaplanır; bu, otomatik testle kanıtlı. (3) Tahmin kaydı maç başlamadan yazılır ve değiştirilemez (veritabanı kuralı). (4) v4 eşikleri dönemin ilk yarısından seçildi, ikinci yarısında ayrıca doğrulandı. |
| Kapsam | 1.251 maç incelendi: 1.151'inde tahmin yayımlandı, 100'ünde model çekimser kaldı (modeller arasında büyük fark vardı). |
| Ayrıca | Otomatik testler, bayat veri hatasının gerçek veriyle kanıtı ve önceki canlı site denetimi. |

Betikler: `scratchpad/denetim/` (`replay.py`, `degerlendir.py`, `banko_esik.py`, `v4_karne.py`, `bayat.py`). Bunlar ürün kodu değil, yalnızca ölçüm aracıdır.

## 1. Site genel olarak ne yapıyor?

Site bir futbol **analiz** sitesidir. Bahis yapmaz, kimseye para yatırtmaz.

1. Maç listesini ve sonuçları bir veri sağlayıcısından (football-data.org) otomatik alır.
2. Her lig için geçmiş maçlardan bir tahmin modeli eğitir ve modeli görmediği maçlarda sınar. Sınavı geçmeyen model yayına çıkmaz.
3. Önümüzdeki 7 günün maçları için maç başlamadan tahmin yazar. Yazılan tahmin sonradan değiştirilemez.
4. Her maç için bir karar kartı üretir: banko, maç sonucu, skor, ilk yarı skoru, ilk yarı, ikinci yarı, KG, 2.5 alt/üst, en güçlü bahis, risk, kısa gerekçe ve OYNA/ELE kararı.
5. Kupon oluşturur. Kupon risk profiline göre ya da hedef orana göre kurulur. Kuponlar sanal portföyde takip edilir.
6. Maç bitince her tahmini gerçek sonuçla karşılaştırır, hataları sınıflandırır, takım hafızasını günceller ve haftada bir modeli yeniden eğitir.
7. Yönetim paneli şunları içerir: kullanıcılar, paketler, sistem sağlığı, yedekler, tasarım, veri gezgini ve onay akışı.

**Kullanım:**
1. Siteye giriş yapın.
2. **Tahminler** sayfasından maçı seçip karar kartını okuyun.
3. Ana sayfadaki "Yaklaşan maçlar"da banko/aday işaretli maçlara bakın.
4. **Kupon Oluştur** sayfasında profil (ya da hedef oran) ve gün aralığı seçin.
5. Nesine'de gördüğünüz oranları kupona elle girin. Kuponu Nesine'de kendiniz oluşturun.
6. **Başarı Oranı** sayfasından geçmiş isabetleri izleyin.

**Otomatik testler (son kod, bu denetimde koşuldu):**
- Başlangıçta: API 222/222, ML 50/50.
- §11 değişikliklerinden sonra: API 223/223, ML 51/51, uçtan uca tarayıcı testleri 17/17. Bunlara erişilebilirlik taraması da dahildir. Gönderilen Windows derlemesiyle koşulan turda 2 kupon testi bir test yarışı yüzünden başarısız oldu: önceki denemenin sonucu ekranda kalıyordu. Test, sunucu cevabını bekleyecek şekilde düzeltildi ve yeniden koşuldu; ikisi de geçti.

## 2. Nesine maçlarını görebiliyor mu?

**Hayır.**

- Nesine'nin herkese açık bir veri arayüzü yok.
- `robots.txt` dosyası bülten, API ve hesap adreslerini otomatik erişime kapatıyor.

Bu yüzden Nesine'den veri çekilmez (ayrıntı: `docs/17-faz4-nesine-raporu.md`).

| Soru | Cevap |
|---|---|
| Nesine'deki bütün maçlar | Hayır. Maç kaynağı football-data.org ücretsiz paketidir. |
| Kaç lig | Ücretsiz paketteki 12 yarışma: Premier League, Championship, La Liga, Serie A, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Şampiyonlar Ligi, Brezilya Serie A, Dünya Kupası ve Avrupa Şampiyonası. **Süper Lig ücretsiz pakette yok.** |
| Bugünkü maçlar | Evet, bu liglerde. 10 dakikada bir güncellenir. |
| Canlı maçlar | Hayır. Tek sunucu kurulumunda kapalı. Ücretsiz paket de buna uygun değil. |
| Gelecek maçlar | Evet. Tahmin ufku 7 gündür. **Denetimde bir hata bulundu:** 2–7 gün sonraki maçların verisi tazelenmiyordu. Bu yüzden canlı sitede maçların çoğu tahminsiz kalıyordu. Hata düzeltildi (§11). |
| Sonuçları otomatik alma | Evet. Dünün ve bugünün maçları saatlik/10 dakikalık aralıkla çekilir; sonuçlar her 30 dakikada işlenir. |
| Eksik karşılaşma | Kaynakta olmayan lig ve maçlar yok. Nesine'deki alt ligler, kupalar ve Türkiye maçları kapsam dışıdır. |
| Nesine ile eşleştirme | Yok. Bağlantı olmadığı için maç kimlikleri eşleşmez. Kullanıcı aynı maçı Nesine'de adından bulur. |

## 3. Oranları nasıl üretiyor? (örnek maçla)

Site **kendi olasılığını** hesaplar. Gerçek oran almaz: Nesine'den de, başka bir bahis şirketinden de almaz.

**Model oranı (adil oran):** 1 ÷ olasılık. Marj yoktur. Kullanıcı Nesine'de gördüğü oranı kupona elle girerse, iki oran yan yana gösterilir ve kaynak "kullanıcı girişi" olarak yazılır.

**Hesap nasıl yapılır?**
1. Birkaç model (Poisson, Dixon-Coles, Elo, lojistik, LightGBM) her takımın beklenen golünü ve maç sonucunu tahmin eder.
2. Ağırlıkları, görülmemiş dönemdeki başarılarına göre otomatik belirlenir.
3. Beklenen gollerden 0-0'dan 10-10'a kadar her skorun olasılığı çıkar (skor tablosu).

Bütün piyasalar bu **tek tablodan** hesaplanır:

| Piyasa | Nasıl hesaplanır |
|---|---|
| 1-X-2 | Ev sahibinin önde olduğu skorların toplamı, eşit skorların toplamı ve kalan |
| KG Var/Yok | İki takımın da gol attığı skorların toplamı |
| Alt/Üst | Toplam golü çizginin üstündeki skorların toplamı |
| Doğru skor | Tablonun kendisi |
| İlk yarı / ikinci yarı | Lig geçmişinden ilk yarıda atılan gol payı ölçülür ve gol dağılımı iki yarıya bölünür. Yalnızca o ligde sınavı geçtiyse gösterilir. 7 ligin 6'sında geçti; Championship'te geçmedi. |

Oranlar maç verisi değiştikçe yeniden hesaplanır ve yeni kayıt olarak yazılır. Eski kayıt silinmez.

**Örnek: Man City – Wolves, 24.01.2026.** Tahmin 21.01'de, maçtan önce yazıldı.

| | Model olasılığı | Model adil oranı | Gerçek kapanış oranı (piyasa ortalaması) |
|---|---|---|---|
| MS 1 | %78,5 | 1.27 | 1.30 |
| MS X | %14,8 | 6.74 | 5.63 |
| MS 2 | %6,6 | 15.05 | 9.50 |
| 2.5 Üst | %65,9 | 1.52 | 1.54 |
| KG Var | %46,9 | 2.13 | — |

Model ile piyasa arasında birkaç önemli fark var:
- Model favoriye piyasa kadar inanıyor.
- Sürprizi (MS 2) piyasadan daha olanaksız görüyor.

## 4. Her maça skor tahmini yapıyor mu?

Evet, yayımlanan her tahmin için yapıyor. Aynı örnek maçın v4 karar kartı:

| Satır | Karar | Gerçek (2-0, İY 2-0) |
|---|---|---|
| **KARAR** | BANKO, risk ORTA | |
| Banko | Maç sonucu: 1 | ✓ |
| Maç sonucu | MS 1 | ✓ |
| Skor | 2-0 | ✓ |
| İlk yarı skoru | İY 1-0 | ✗ |
| İlk yarı | İY 1 | ✓ |
| İkinci yarı | 2Y 1 | ✗ (2Y 0-0) |
| KG | ELE (net değil) | — |
| Toplam gol | 2.5 ÜST | ✗ |
| En güçlü bahis | Maç sonucu: 1 | ✓ |

Kartın gerekçe bölümü şunları yazdı:
- Elo güç farkı 356.
- Benzer koşullardaki 40 geçmiş maçta 23 ev sahibi galibiyeti.
- Son 5 maçta iki takım da maç başına 1.2 puan almış.
- Senaryo: "Favori ilk yarıda geriye düşerse maçı çevirme şansı düşük, en az beraberlik şansı yüksek".

**Aynı haftadan ters örnek: Arsenal – Man United, 25.01.2026.**
- Model: ev sahibi %67,6 (adil oran 1.48; piyasa 1.54).
- v4 kararı: BANKO "Maç sonucu: 1".
- Gerçek sonuç: 2-3. Banko tutmadı.

Hiçbir banko kesin değildir.

## 5. Banko ve kupon sistemi

| Soru | Cevap |
|---|---|
| Banko belirliyor mu? | Evet. v4'te yalnızca maç sonucundan (1/X/2) seçiliyor (§11). |
| Hangi verilere göre? | Model olasılığı (eşik) ve veri kontrolleri: iki takımın da en az 10 geçmiş maçı olmalı; modelin o ligdeki test güvenilirliği düşük olmamalı; veri güncel olmalı; verilerde çelişki olmamalı. Biri bozuksa ELE. |
| Bütün Nesine maçları arasından mı? | Hayır. Yalnızca veri kaynağındaki liglerden (§2). |
| Kupon birleştirme | Evet: 1–12 maç (pakete göre), profil (düşük, dengeli, yüksek risk) veya hedef oran (ör. 20 kat). |
| Toplam oran | Modelin adil oranıyla hesaplanır. Nesine oranı elle girilirse onunla da hesaplanır. |
| Risk analizi | Var. Birleşik olasılık hem kesin hesapla hem de 10.000 ve 50.000 denemelik Monte Carlo ile hesaplanır; ikisinin tuttuğu kontrol edilir. Aynı maçtan bağımlı seçimler varsa uyarı verilir. |
| Nesine'de olmayan bahis | Kullanılan piyasalar standarttır: MS, çifte şans, alt/üst, KG, İY, İY/MS. Ama Nesine'nin o maçı listeleyip listelemediği doğrulanamaz; kartta bu yazar. |
| Nesine ile eşleşme | Otomatik değil. Kullanıcı kuponu Nesine'de elle kurar. |

**Örnek kupon (test verisiyle):**
- Hedef oran 4 kat istendi.
- Kupon MS / 2.5 / KG seçimlerinden oluştu; adil oran 2–8 aralığında.
- Kaydedilen kupon değiştirilemez.
- 6 maçlık düşük risk kuponu istenince "yeterli seçim yok" dendi; nedeni sayılarla yazıldı (`test_coupons_api.py`).

## 6. Nesine hesap ve kupon aktarımı

| Soru | Cevap |
|---|---|
| Hesap bağlantısı | Yok. Resmî ve izinli bir giriş yöntemi (ör. OAuth) bulunamadı. Hesap adresleri `robots.txt`'te kapalı. |
| Kuponu Nesine'ye aktarma ve kaydetme | Hayır. Belgelenmiş bir aktarım yöntemi yok; Kupondaş yalnızca Nesine içinde çalışıyor. |
| Teknik engel | Resmî arayüz yok ve otomatik erişim yasak. Kullanıcı şifresi, SMS kodu ya da çerez kullanmak güvenlik ve kullanım koşulları açısından kabul edilemez. Bahis aracılığının hukuki boyutu da var (M-G4). |
| Elle yöntem | Var. Kupon kartındaki "Kupon listesini kopyala" düğmesi maç–seçim listesini verir. Nesine'de aynı seçimler elle eklenir ve oranlar siteye geri girilir. |

## 7. Yapay zekâ ve araştırma derinliği

| Özellik | Gerçekten çalışıyor mu? | Kanıt |
|---|---|---|
| Monte Carlo | Evet | Kupon motoru 10.000 ve 50.000 denemeyle kesin hesabı doğruluyor (testler). |
| Poisson / Dixon-Coles | Evet | 7 ligin hepsinde eğitildi. Ağırlıklar lige göre değişiyor; ör. Premier League'de Poisson %87 + lojistik %13. Katkısı %2'nin altında kalan model otomatik dışlanıyor. |
| Elo, lojistik, LightGBM | Evet | Bundesliga'da dört model birlikte kullanıldı: Elo %40, Dixon-Coles %36, LightGBM %19, lojistik %5. |
| xG / xGA | **Hayır** | Veri kaynağında yok. Kartta "veri yok" yazar. |
| Sakat / cezalı oyuncu, kadro | **Hayır** | Kaynakta yok. |
| Taktik analizi | **Hayır** | Kaynakta yok. Rakip türü yalnızca güce göre ayrılıyor. |
| Hava durumu | **Hayır** | Kaynakta yok. |
| İlk / ikinci yarı ayrı modelleme | **Kısmen** | İlk yarı gol payı ölçülüyor ve bir sınav kapısından geçiyor: 6 ligde geçti, Championship'te geçmedi. Ancak yarı **sonucu** isabeti zayıf (§9). |
| Takım davranış hafızası | Evet | Tekrar oynatma sonunda 7 ligde takım profilleri yazıldı (ör. Premier League: 27 takım). |
| Geçmiş sonuçlardan öğrenme | Evet | Bkz. §8. |
| Modeller arası fark kontrolü | Evet | Fark büyükse tahmin yayımlanmaz. 1.251 maçın 100'ünde bu nedenle çekimser kalındı. Kartta "model çatışma düzeyi" gösterilir. |

## 8. Sistemin kendini geliştirmesi

| Soru | Cevap | Kanıt |
|---|---|---|
| Sonuçları otomatik kaydediyor mu? | Evet | Tekrar oynatmada 1.251 maç otomatik sonuçlandı. |
| Tahmini gerçekle karşılaştırıyor mu? | Evet | Her maç için bir kez, değiştirilemez inceleme yazıldı (1.251 inceleme). |
| Hata nedenlerini analiz ediyor mu? | Evet, kategoriye göre | Ör. "Banko tutmadı", "Sürpriz sonuç: modelin açık favorisi kazanamadı", "Kadro/taktik/hava değerlendirilemedi: veri yok". |
| Takım davranışını öğreniyor mu? | Evet | Profiller sürümlü, değiştirilemez. Davranış cümlesi yalnızca en az 8 örnek varsa yazılır. |
| Başarı oranlarını hesaplıyor mu? | Evet | Başarı Oranı sayfası; günlük, haftalık ve aylık rapor. |
| Yeni modeli test ediyor mu? | Evet | Haftalık yeniden eğitim yapılır. Terfi için en az 100 test maçı gerekir ve yeni model rastgele tahminden ve mevcut şampiyondan kötü olmamalıdır. Terfi denetim kaydına yazılır. |
| Gerçekten öğreniyor mu? | **Kısmen** | Model, yeni maçlar eklendikçe haftalık yeniden eğitimle güncelleniyor; bu gerçek bir öğrenme. Ancak hata analizinin sonuçları modele otomatik geri beslenmiyor; insan okuması için. Model hâlâ piyasanın gerisinde (§9). |

## 9. Gerçek performans testi

### 9a. Eğitimdeki görülmemiş test dönemi

Test dönemi yaklaşık Şubat 2025 – Ocak 2026, toplam 2.309 maç. Karşılaştırma için tekdüze (her sonuca 1/3) tahminin değerleri: Brier 0,667, log loss 1,099. Düşük olan daha iyidir.

| Lig | Maç | 1-X-2 isabeti | Brier | Log loss |
|---|---|---|---|---|
| Premier League | 329 | %54,4 | 0,577 | 0,968 |
| Championship | 477 | %46,8 | 0,634 | 1,051 |
| Bundesliga | 259 | %49,4 | 0,611 | 1,023 |
| Serie A | 327 | %51,7 | 0,596 | 0,997 |
| La Liga | 326 | %54,9 | 0,561 | 0,949 |
| Ligue 1 | 290 | %54,5 | 0,573 | 0,969 |
| Süper Lig | 301 | %52,5 | 0,579 | 0,975 |

Aynı dönemde skor ve piyasa isabetleri (2.309 maç):

| Ölçü | İsabet |
|---|---|
| Doğru skor, Top-1 | 299 (%12,9) |
| Doğru skor, Top-3 | 750 (%32,5) |
| KG | 1.225 (%53,1) |
| 2.5 alt/üst | 1.260 (%54,6) |

İlk yarı modelinin log loss'u 6 ligin hepsinde saf tahminden iyi çıktı (ör. La Liga 1,008 / 1,060).

### 9b. Tekrar oynatma (15.01.2026 → sezon sonu, maçtan önce yazılmış tahminler)

1.151 yayımlanmış tahmin; oranlar gerçek kapanış oranlarıdır.

| Ölçü | v3 (denetim anındaki kod) | v4 (yeni kurallar, aynı kayıtlar) |
|---|---|---|
| Banko | 235/273 (%86,1). Ancak bankoların çoğu 1.5 Üst, 3.5 Alt ve çifte şanstı; oranları ~1.05–1.25. | 108/142 (%76,1). Ayrı doğrulama döneminde 49/68 (%72,1). Ortalama oran 1.40. |
| Aday | 414/504 | 47/80 (%58,8) |
| En güçlü bahis | 944/1.151 (%82). Çoğu düşük oranlı seçim. | 253/394 (%64,2). Ortalama oran 1.54. |
| Maç sonucu 1-X-2 | 394/714 (%55,2) | aynı |
| Doğru skor | 124/1.151 (%10,8)* | aynı |
| Skor ilk 3 | 375/1.151 (%32,6) | v4'te gösterilmiyor |
| İlk yarı skoru | 262/907 (%28,9) | aynı |
| İlk yarı kararı | 625/905 (%69,1). Çoğu "İY 0.5 Üst" ve "İY 1.5 Alt". | 73/139 (%52,5). Yalnızca İY 1/X/2. |
| İkinci yarı kararı | 649/907 (%71,6). Çoğu "2Y 0.5 Üst". | 105/205 (%51,2). Yalnızca 2Y 1/X/2. |
| KG | 162/274 (%59,1) | aynı |
| Alt/Üst | 697/1.017 (%68,5). 1.5 ve 3.5 yedek çizgileri dahil. | 235/413 (%56,9). Yalnızca 2.5. |

\* v3'teki sonuç takibi, yayımlanmamış (ELE) kayıtların skorunu da ıska sayıyordu. Bu kodda düzeltildi (§11). Tablodaki 124/1.151 yalnızca yayımlanmış tahminlerdir.

**Kalibrasyon (model "%X" dediğinde gerçekte ne oldu?):**

| Piyasa | Model ne dedi | Gerçekte |
|---|---|---|
| Maç sonucu | %65–70 | %77 |
| Maç sonucu | %70–75 | %76 |
| 2.5 Alt/Üst | %65–75 | %57–58 |
| KG | %65–70 | %53 |

Maç sonucunda model dürüst, 2.5 ve KG'de aşırı emin. v4 bu yüzden bankoyu yalnızca maç sonucundan çıkarıyor.

### 9c. ROI ve CLV (gerçek kapanış oranlarıyla, sabit 1 birim)

| Ölçü | Sonuç |
|---|---|
| v3 maç sonucu kararları | 714 bahis, ROI **−%8,2** |
| v3 2.5 kararları | 413 bahis, ROI **−%10,1** |
| v4 banko | 142 bahis, ortalama oran 1.40, ROI +%5,4. Doğrulama döneminde −%0,5. Yani **kabaca başa baş; kazanç üstünlüğü kanıtlanmadı**. |
| CLV (Bet365 açılış → kapanış, MS seçimleri) | Ortalama **−%0,44**. Piyasa, modelin seçtiği tarafa doğru hareket etmiyor. |
| Piyasa karşılaştırması | Aynı 1.151 maçta model log loss'u 1,014; Pinnacle kapanış olasılıkları 0,991. **Piyasa modelden daha iyi tahmin ediyor.** |

**Sonuç:** Model rastgeleden açıkça iyi ve maç sonucu olasılıkları dürüst. Ama bahis piyasasını yenmiyor. "Yüksek oranlı ama tutan banko" verisel olarak yok:
- Gerçekten tutan bankoların oranı ~1.40.
- 50 ₺'yi 1.000 ₺ yapmak 20 kat ister. Bu da ~9 bankolu bir kupon demek; tutma olasılığı yaklaşık %4'tür (0,70⁹).

### 9d. Canlı site (önceki denetim)

| Bulgu | Değer |
|---|---|
| Önümüzdeki 8 gündeki maçlar | 110 maçın yalnızca 8'inde yayımlanmış tahmin vardı; nedeni bayat veri hatası. |
| Sonuçlanmış 104 tahmin | 1-X-2 isabeti %46,2, Brier 0,617, log loss 1,031 |
| İlk yarı (96 maç) | log loss 1,115: saf tahminden kötü |
| Kurulu kod | Sunucuda eski paket kurulu; son kod yüklenmedi. |

## 10. Sonuç raporu

Durumlar §11'deki değişikliklerden sonraki son koda göredir.

| Özellik | Durum | Açıklama |
|---|---|---|
| Nesine maçlarını çekme | **Çalışmıyor** | İzinli yöntem yok. Maçlar football-data.org'dan geliyor. |
| Tüm ligleri tarama | **Kısmen** | Ücretsiz paketin 12 yarışması. Süper Lig ve alt ligler yok. Canlı skor kapalı. |
| Gerçek oranları alma | **Çalışmıyor** | Otomatik oran yok (M-G2). Nesine oranı kupona elle girilebilir. |
| Skor tahmini | **Çalışıyor** | Her yayımlanan maçta tek skor. İsabet %10,8 (Top-1, tekrar oynatma); test döneminde %12,9. |
| İlk yarı tahmini | **Kısmen** | İY skoru ve İY 1/X/2 veriliyor (6/7 ligde). Sonuç isabeti zayıf (%45–53). |
| İkinci yarı tahmini | **Kısmen** | 2Y 1/X/2, isabet ~%51. |
| KG Var/Yok | **Kısmen** | Çalışıyor ama isabet ~%59 ve model aşırı emin. |
| Alt/Üst | **Kısmen** | Yalnızca 2.5. İsabet ~%57; model aşırı emin. |
| Banko belirleme | **Çalışıyor** | Yalnızca maç sonucu. ~%72–76 isabet, ortalama oran ~1.40. Kesin değil; kazanç üstünlüğü yok. |
| Otomatik kupon | **Çalışıyor** | Profil ve hedef oran. Seçimler MS, 2.5 ve KG. Toplam olasılık Monte Carlo ile doğrulanıyor. |
| Nesine'ye kupon aktarma | **Çalışmıyor** | Resmî yöntem yok. Elle aktarım için kopyalama listesi var. |
| Otomatik öğrenme | **Kısmen** | Sonuç → inceleme → hafıza → haftalık yeniden eğitim ve sınav çalışıyor. Hata analizi modele otomatik geri beslenmiyor. Sunucuda son kod henüz kurulu değil. |

### Soruların cevapları

1. **Bu site şu an ne yapabiliyor?**
   - Desteklenen liglerde maçları otomatik alır, tahmin modelini eğitir ve sınar.
   - Maçtan önce değiştirilemez tahmin yazar.
   - Her maç için karar kartı üretir: banko, skor, MS, KG, 2.5, İY/2Y, en güçlü bahis, risk ve gerekçe.
   - Kupon kurar, sanal portföyde izler.
   - Sonuçlardan rapor çıkarır, takım hafızası tutar, haftada bir modeli yeniler.

2. **Nesine'deki bütün maçları görebiliyor mu?** Hayır. Nesine'ye bağlantı yok. Yalnızca veri sağlayıcının liglerini görür; Süper Lig ücretsiz pakette yok.

3. **Her maç için skor tahmini verebiliyor mu?** Tahmin yayımlanan her maç için evet: tek skor ve ilk yarı skoru. Model verisi yetersizse ya da modeller anlaşamıyorsa maç ELE edilir ve nedeni yazılır. Doğru skor doğası gereği zordur: ~10 maçta 1.

4. **Doğrudan banko ve bahis tercihi sunabiliyor mu?** Evet.
   - BANKO / ADAY / ELE kararı ve "en güçlü bahis" verilir.
   - Banko yalnızca maç sonucundan çıkar. Geçmiş testte yaklaşık 10'da 7 tuttu ve oranı düşüktür (~1.40).
   - Yüksek oranlı ve güvenilir banko verisel olarak yok.

5. **Otomatik kupon hazırlayabiliyor mu?** Evet: risk profiline ya da hedef orana göre. Ama kuponun tutma olasılığı seçim sayısıyla hızla düşer ve kartta yazılıdır.

6. **Kuponu Nesine hesabıma aktarabiliyor mu?** Hayır. Resmî yol yok ve şifre ya da çerez kullanmak kabul edilemez. Kupon Nesine'de elle oluşturulur.

7. **Sistem gerçek anlamda öğreniyor mu?** Kısmen.
   - Yeni maçlarla haftalık yeniden eğitim ve sınav gerçekten çalışıyor.
   - Hata incelemesi ve takım hafızası kayıt altında.
   - Hatalardan kendi kurallarını değiştirmiyor. Bu denetimdeki eşik değişikliği gibi kararlar ölçüme dayanarak insan onayıyla yapılıyor.

8. **Şu an hangi özellikler eksik?**
   - Nesine bağlantısı (veri, hesap, kupon).
   - Gerçek oran akışı (M-G2), dolayısıyla otomatik ROI ve CLV.
   - Süper Lig ve alt ligler.
   - Canlı maç.
   - Oyuncu, kadro, sakatlık, xG, taktik ve hava verisi.
   - 2.5 / KG için kalibrasyon.
   - Sunucuya son kodun kurulması.

9. **Sistemi istediğiniz seviyeye getirmek için ne gerekiyor?**
   1. **Son paketi sunucuya kurmak.** Bayat veri düzeltmesi ve v4 kararları ancak o zaman canlıda çalışır.
   2. **Ücretli ve lisanslı bir veri sağlayıcısı (M-G1).** Süper Lig, kadro/sakatlık, xG ve canlı skor gerekir; ör. API-Football veya Sportmonks.
   3. **Lisanslı bir oran sağlayıcısı (M-G2).** Model ile piyasayı her maçta karşılaştırmak, gerçek ROI/CLV ölçmek ve yalnızca "piyasadan iyi" fırsatları göstermek için gerekir.
   4. **2.5 / KG kalibrasyonu ve ilk yarı sonucu modelinin iyileştirilmesi.** Bunlar ancak yeni veriyle sınanarak yapılmalı.
   5. Nesine ile resmî iletişim (veri lisansı) ve hukuk görüşü (M-G4).

   **Gerçekçi beklenti:** Hiçbir model "yüksek oranlı ve kesin" banko üretemez. Piyasa oranları zaten çok bilgili. Amaç küçük ama ölçülebilir bir üstünlük olmalı.

## 11. Denetim sonrası yapılan değişiklikler (kullanıcı isteği)

| Değişiklik | Neden | Kanıt |
|---|---|---|
| **Bayat veri hatası.** Tahmin, maçın son kaydı değişince (durum veya çekimserlik nedeni) yeniden yazılıyor. 2–7 gün sonraki maçlar 6 saatte bir tazeleniyor; açılışta istekler kademeli gönderiliyor. | Gerçek veri deneyi: 9 maç bayat veri yüzünden çekimser yazıldı; veri tazelenince **0** yeni tahmin yazıldı. Canlı sitede 110 maçın 102'si bu yüzden tahminsizdi. | `test_stale_abstention_rewritten_after_refresh` |
| **Banko yalnızca maç sonucu**, eşik %65. ADAY eşiği %60. | 7 ligin kalibrasyonu: MS dürüst, 2.5 ve KG aşırı emin. Eşik seçim döneminden seçildi, doğrulama döneminde ~%70–72 tuttu. Daha yüksek eşik isabeti artırmadı. | `banko_esik.py`, `v4_karne.py`, `test_v4_banko_only_from_match_result` |
| **1.5 Üst, 3.5 Alt, çifte şans ve yarılardaki 0.5 Üst / 1.5 Alt kararları kaldırıldı.** Toplam gol yalnızca 2.5; yarı kararları yalnızca 1/X/2. Otomatik kupon ve en güçlü seçim de yalnızca MS, 2.5 ve KG kullanıyor. Elle kupon kurarken bütün piyasalar açık. | Kullanıcı isteği. Bu seçimler kendiliğinden tutup oranı çok düşük olduğundan "banko" anlamını bozuyordu. | `test_coupon_engine.py`, `test_decision.py` |
| **Alternatif skorlar kaldırıldı.** Tek skor veriliyor. | Kullanıcı isteği | Web karar kartı, Başarı Oranı |
| **En güçlü bahis:** MS ≥ %55; yoksa 2.5 veya KG ≥ %70; yoksa ELE. | Doğrulamada ~%65 | `v4_karne.py` |
| **Hedef oranlı kupon:** ideal maç sayısının çevresi deneniyor ve hedefe en yakın kupon seçiliyor. | Seçilebilen piyasalar azaldığı için 50 kat hedefte 167 kat çıkıyordu. | `test_target_odds_coupon_hits_requested_fair_odds` |
| **Sonuç takibi düzeltmesi:** ELE (yayımlanmamış) kaydın skoru artık ıska sayılmıyor. | Karnede doğru skor oranı olduğundan düşük görünüyordu. | `test_evaluate_results` |
| **Kart notu:** "Banko yalnızca maç sonucundan seçilir; testte yaklaşık 10'da 7 tuttu; oranları genellikle düşüktür." | Dürüst beklenti | `components/decision.tsx` |

Karar sürümü: **4**. Eski incelemeler kendi sürüm numarasıyla saklıdır (değiştirilemez).

## 12. "Her maça banko skor" — Tüm maçlar listesi (kullanıcı isteği)

Ana sayfada varsayılan sekme artık **Tüm maçlar**. Önümüzdeki 7 günün her maçı tek satırda gösterilir: saat, maç, **skor tahmini**, **banko / tercih** ve karar.

| Maç durumu | Satırda ne yazar |
|---|---|
| Güçlü favori var (maç sonucu ≥ %65) | **Banko:** "Maç sonucu: 1/X/2" (vurgulu) |
| Biraz zayıf (%60–65) | **Aday:** seçim |
| Güçlü favori yok | **Tercih:** en güçlü bahis (banko diye etiketlenmez) |
| Hiçbiri yeterince güçlü değil | "Net tercih yok" |
| Tahmin yayımlanmamış | "Tahmin yok" ve nedeni; ör. "Modeller arasında büyük fark", "Maç verisi güncel değil" |

Skor tahmini, tahmini yayımlanan her maçta verilir. Banko ise **zorla her maça verilmez**: gerçek veride bankoların ~10'da 7'si, banko olmayan "en güçlü tercih"lerin ~%64'ü tuttu. Her maça "banko" demek, bu ayrımı yok eder.

Sunucu tarafı (`GET /v1/predictions/upcoming`):
- `skipped`: tahmini olmayan maçlar ve nedenleri.
- `limit` en fazla 200.

Testler:
- `test_upcoming_strongest_picks_respect_plan`
- E2E `basket.spec.ts` (tablo ve erişilebilirlik)


## 13. Sade ana sayfa; skor ve banko herkese açık (kullanıcı isteği: "skor vermiyor, çok karışık")

**Neden skor görünmüyordu?** Skor ve banko yalnızca PRO paketlilere gösteriliyordu. Yönetici hesabı da dahil, girişsiz ya da PRO'suz bakan herkes skor yerine "PRO paket" görüyordu.

**Değişiklikler:**
- **Herkese açık bilgiler:** skor tahmini, maç sonucu, banko/aday (yalnız MS) ve karar artık giriş ya da paket gerektirmez (`/v1/predictions/upcoming`, `FREE_DECISION_KEYS`).
- **Paketli kalanlar:** KG, gol çizgileri, ilk ve ikinci yarı, kupon ve ayrıntılı analiz. 2.5 ya da KG'den gelen "en güçlü tercih" paketsiz kullanıcıya gösterilmez.
- **Ana sayfa sadeleştirildi:**
  - Kaldırılanlar: büyük tanıtım alanı, istatistik kartı, sekmeler, "günün maçları", ilkeler, paketler, SSS.
  - Kalanlar: kısa başlık, veri durumu, **maç listesi** ve üç bağlantı (kupon, tüm maçlar, başarı oranı).
- **Maç kartı:**
  - Lig, saat ve geri sayım.
  - İki takım armasıyla, ortada büyük skor.
  - Altında rozet: **BANKO · MS 1**, **ADAY**, **Tercih**, "Net tercih yok" ya da "Tahmin yok" ve nedeni.
- **Filtreler:** Tümü / Bugün / Yarın / Sadece banko; gün başlıkları.
- **Telefon görünümü:** başlık küçük, açıklama gizli, takım adları armanın altında iki satıra kadar.

**Testler:** API 224/224; E2E 17/17 (temiz demo veritabanı, gönderilen Windows derlemesi).


## 14. Skor ile karar çelişkisi giderildi — karar sürümü 5 (kullanıcı: "1-1 diyor, MS 1 diyor; mantıksız")

**Örnek:** Chelsea – Crystal Palace.
- Karar kartı **MS 1** diyordu.
- Skor **1-1**'di.
- Toplam gol **2.5 ÜST**'tü, ama 1-1'de toplam 2 gol var.

**Neden?** İki hesap farklı soruya cevap veriyordu.
- *Maç sonucu*, ev sahibinin kazandığı bütün skorların (1-0, 2-0, 2-1…) toplam olasılığına bakıyor.
- *Skor* ise tek tek skorların en olasısını seçiyor. Beraberlik olasılığı az sayıda skorda (1-1, 0-0) toplandığı için tek başına en olası skor çoğu zaman 1-1 çıkıyor.

Matematik olarak ikisi de doğru, ama birlikte okununca çelişkili görünüyor.

**Düzeltme:** Skor artık kartın kararlarıyla **uyumlu** en olası skor.
- MS 1 ise ev sahibinin kazandığı skorlar arasından seçilir.
- 2.5 ÜST ise 3+ gollü skorlar arasından seçilir.
- KG VAR ise iki tarafın da gol attığı skorlar arasından seçilir.
- Bu koşullar birlikte sağlanamazsa en düşük öncelikli koşul bırakılır: önce KG, sonra 2.5.
- İlk yarı skoru da İY kararına uyar ve maç skorunu geçemez.

**Gerçek veriyle ölçüm** (7 lig, 1.151 maç, aynı kayıtlar):

| | Doğru skor | İlk yarı skoru |
|---|---|---|
| Eski | 124 (%10,8) | 262 (%28,9) |
| Yeni | **130 (%11,3)** | **265 (%29,2)** |

İsabet düşmedi.

**Test:** `test_score_consistent_with_result_and_goals`. API 225/225, ML 51/51.


## 15. Mobil kart: dokununca açılan tahmin (kullanıcı isteği, örnek ekran görüntüsüyle)

**Kart düzeni:**
- Üstte **lig etiketi** ve **gün/saat etiketi**.
- Ortada iki büyük **takım arması** (yuvarlatılmış kutuda) ve aralarında **VS**.
- Altta **"Tahmini gör"** çubuğu. Dokununca açılanlar:
  - büyük **skor tahmini**,
  - **BANKO / ADAY / Tercih** rozeti,
  - **Ayrıntılı analiz** bağlantısı.
- En altta "★ Banko maç" etiketi (kapalıyken de görünür) ve geri sayım.
- Tahmini olmayan maçta çubuk yerine "Tahmin yok" ve nedeni yazar.

**Bilinçli fark:** Örnekteki kredi ve kilit sistemi eklenmedi; tahminler herkese açık.

**Erişilebilirlik:** Çubuk `aria-expanded` özellikli bir buton.

**Testler:** E2E 17/17. Kartın açılması ve açık kartın erişilebilirlik taraması da test ediliyor.


## 16. Yarı seçimleri: İY KG Var, 2Y KG Var, İY/MS, İY sonucu (kullanıcı: "yüksek oranlı… İY ve 2Y KG Var gibi olanlar da görünsün")

**Önemli not (kullanıcıya açıkça söylendi):** Yüksek oran ile kesin tutmak birbirinin tersidir. Oran, tutma olasılığından gelir. Bu yüzden her seçimin yanında oran ve tutma sıklığı birlikte yazar.

**Gerçek veriyle ölçüm** (7 lig, ilk yarı verisi olan 907 görülmemiş maç):

| Seçim | Model | Gerçek | Ortalama adil oran | Karar |
|---|---|---|---|---|
| İY KG Var | %19 | %19 | ~5.5 | gösterilir |
| 2Y KG Var | %26 | %30 | ~4.1 | gösterilir (model temkinli) |
| İY sonucu (en olası) | %45 | %45 | ~2.2 | gösterilir |
| İY/MS (en olası) | %33 | %32 | ~3.2 | gösterilir |
| 2Y sonucu (en olası) | %45 | %39 | — | **gösterilmez** (model aşırı emin) |

**Uygulama:**
- Sunucu: `decision.half_extras`, kararda `extras`. Ana sayfa listesinde herkese açık. Yalnızca ilk yarı modeli o ligde sınavı geçtiyse hesaplanır.
- Kart: "Tahmini gör" açılınca "Yarı seçimleri" listesi çıkar. Her satırda seçim, yüzdesiz sıklık ("≈ 5 maçta 1") ve modelin adil oranı (1 ÷ olasılık) yazar; yüksek orandan düşüğe sıralıdır.
- Oranlar bahis şirketi oranı değildir; kartta bu da yazar.

**Test:** `test_half_extras_odds_and_chance`. API 226/226, E2E 17/17.


## 17. "Site sürekli kullanıcıyı atıyor" düzeltmesi + daha canlı mobil tasarım

**Neden atıyordu?**
- Oturumlar veritabanında saklanıyor: site 30 gün, yönetim paneli 8 saat. Sunucu yeniden başlasa da silinmiyor.
- Ama web tarafı, oturum sorgusu (`/v1/auth/me`) **geçici olarak** başarısız olunca kullanıcıyı "giriş yapmamış" gösteriyordu. Bu durum sunucu yeniden başlarken, yoğunken ya da bağlantı kısa süre kopunca oluşuyor.
- Sonuç: üst menüde "Giriş / Ücretsiz başla", sayfalarda "giriş yapın" çıkıyordu. Yalnızca bir kez yeniden deneniyordu.

**Düzeltme:**
- **Yeniden deneme:** geçici hatalarda (bağlantı yok, 5xx) oturum sorgusu ~30 saniye boyunca artan aralıkla en fazla 6 kez denenir; bu sürede sayfa "yükleniyor" kalır.
- **Çıkış yalnızca 401'de:** kullanıcı ancak sunucu açıkça "oturum yok" (401) derse çıkmış sayılır.
- **Uzun kesintide:** "Oturumunuz kapanmadı; sunucu yanıt vermedi — yeniden deneyin" uyarısı çıkar (`SessionError`); giriş sayfasına yönlendirilmez.
- **Üst menü:** oturum yüklenirken "Giriş" düğmesi yerine nötr bir yer tutucu gösterilir.
- **Test:** E2E'de oturum sorgusu iki kez 503 döndürülür; kullanıcı panelde kalır ve çıkmış görünmez.

**Mobil tasarım:**
- Renkli özet şeridi: bugün maç / 7 günde maç / banko.
- Kayarken üstte sabit kalan, yana kaydırılabilir filtreler.
- Banko kartında yumuşak parlayan çerçeve ve köşede "BANKO" şeridi.
- 2 saat içinde başlayacak maçta yanıp sönen "Yakında" işareti.
- "Tahmini gör" çubuğunda süzülen ışık; açılan panelde yumuşak giriş.
- "Hareketi azalt" ayarı açık olan cihazlarda animasyonlar durur.

**Testler:** E2E 17/17 + oturum dayanıklılığı testi.


## 18. KG listesi; "günde yalnızca 3–4 maç" sorunu (kullanıcı isteği)

**KG listesi:**
- Ana sayfaya **"KG Var"** filtresi eklendi.
- Kartta "KG Var" rozeti görünür; açılan panelde "Karşılıklı gol: KG VAR/YOK" yazar.
- KG kararı artık paketsiz kullanıcıya da açık.
- Dürüst not: KG Var tahminleri geçmiş testte ~10 maçta 6 tuttu (162/274); banko değildir.

**Neden az maç?** Veri kaynağı football-data.org ücretsiz paketi. Yalnızca 12 büyük lig ve kupayı kapsıyor; Süper Lig yok.

**Çözüm (M-G1, kullanıcı kararı gerekiyor):** API-Football uyarlayıcısı kodda zaten var ve test edildi (`football/providers/api_football.py`). Bu sağlayıcı yaklaşık 1.100 lig kapsar. Plan ve fiyatlar (Aralık 2026 araması):

| Plan | Günlük istek | Aylık fiyat |
|---|---|---|
| Free | 100 | ücretsiz |
| Pro | 7.500 | ~$19 |
| Ultra | 75.000 | ~$29 |
| Mega | 150.000 | ~$39 |

**Geçiş için gerekenler:**
1. Kullanıcı anahtarı kendisi `futbol.env` dosyasına yazar.
2. Takip edilecek lig listesi seçilir (~30–60 lig). Tüm ligler değil: 6 GB bellekli sunucuda lig başına model eğitimi gerekiyor.
3. `tahmin-hazirla` çalıştırılır.

**Kendini güncelleme zaten otomatik:**
- Maç verisi: bugün 10 dakikada bir, yarın saatte bir, 2–7 gün sonrası 6 saatte bir.
- Tahminler: 30 dakikada bir.
- Sonuç ve inceleme: 30 dakikada bir.
- Takım hafızası: 6 saatte bir.
- Model eğitimi ve sınav: haftalık.

**Testler:** API 226/226, E2E 17/17.


## 19. İki ücretsiz kaynak birlikte: football-data.org + football-data.co.uk (kullanıcı: "şuanki ve 2'yi birleştirebiliyor muyuz")

**Yapı:**

| Kaynak | Ligler | Güncelleme |
|---|---|---|
| football-data.org (mevcut) | 12 büyük lig ve kupa | bugün 10 dakikada bir, yarın saatlik, 2–7 gün sonrası 6 saatte bir |
| football-data.co.uk (yeni, anahtarsız CSV) | Birincil kaynakta **olmayan** ligler (aşağıdaki liste) | yaklaşan maçlar saatlik, sonuçlar 12 saatte bir |

Yeni kaynağın varsayılan ligleri:
- **Ana ligler:** Süper Lig (T1), League One/Two (E2/E3), İskoçya Premiership/Championship (SC0/SC1), 2. Bundesliga (D2), Serie B (I2), LaLiga 2 (SP2), Ligue 2 (F2), Belçika (B1), Yunanistan (G1).
- **Ek ligler:** Arjantin, Avusturya, Danimarka, İsviçre, Polonya, Norveç, İsveç, Meksika, ABD, Japonya.

Çakışan ligler (Premier League, Bundesliga, Brezilya…) yeni kaynaktan alınmaz; aynı lig iki kez görünmez.

**Kod:**
- `football/csv_source.py`: CSV satırları ortak `FixtureData` biçimine çevrilir ve mevcut `FootballStore` ile saklanır. Böylece tahmin, eğitim, sonuçlandırma, inceleme ve hafıza iki kaynakta aynı çalışır.
- Saatler İngiltere saatinden UTC'ye çevrilir.
- Bir dosya alınamazsa diğerleri devam eder.
- Kaynakta tarihi değişen maç 4 gün sonra "ertelendi" sayılır.
- Bayatlık kuralı kaynağa göre: dosya kaynağında yaklaşan maç bilgisi 30 saate kadar güncel sayılır. Yoksa "1 saatten eski" kuralı bu kaynakta maçları gereksiz çekimser bırakırdı.

**Ayarlar ve komutlar:**
- Ayar: `MI_FOOTBALL_CSV_LEAGUES` (boş = kapalı).
- Komut: `mi-admin csv-import [--fixtures-only]`.
- Zamanlayıcı işleri: `csv-fixtures` (saatlik), `csv-results` (12 saatte bir).
- Windows: `futbol.ps1 tahmin-hazirla` ayarı ekler, içe aktarır ve yeni ligler için model eğitir.

**Gerçek veriyle deneme (2026-12-02):**
- 4 lig 32 saniyede içe aktarıldı: Süper Lig 1.145, 2. Bundesliga 1.035, Arjantin 2.760, İskoçya 779 maç. Veriler 30.11.2026'ya kadar güncel.
- Süper Lig modeli eğitildi: görülmemiş 211 maçta 1X2 isabeti %57, log loss 0,987.
- İskoçya'nın yaklaşan 6 maçının 5'ine tahmin yazıldı.

**Sınırlar:**
- Sonuçlar kaynakta haftada birkaç kez güncellenir; karneye işlenme 1–3 gün gecikebilir.
- Canlı skor yok.
- Yaklaşan maç listesi kaynakta hafta içi güncellenir. Süper Lig hafta sonu maçları genelde Cuma günü gelir.
- Ek liglerde ilk yarı skoru yok, bu yüzden yarı tahminleri verilmez.
- **Kullanım şartı:** sitede indirme yasağı yok, yalnızca doğruluk garantisi verilmediği yazıyor. Ücretli paket satışında ticari kullanım için kaynak sahibinden izin istenmesi önerilir (M-G4).

**Testler:** `test_csv_source.py` (7 test); API 233/233, ML 51/51.
