# A–Z araştırma protokolü: karar kartı, kapsam, sonuç takibi, kendini geliştirme (2026-12)

Kullanıcı isteği: "ULTIMATE A–Z FOOTBALL RESEARCH PROTOCOL". Her maç için yedi karar (BANKO, direkt skor,
KG, ilk yarı, ikinci yarı, toplam gol, oyna/ele) üretilecek. Yüzde gösterilmeyecek. Veri eksikse ELE
denecek, veri uydurulmayacak. Protokol yalnızca metin olarak kalmayacak; projenin veri, tahmin ve sonuç
takip altyapısına uygulanacak.

## 1. Ne yapıldı

| Parça | Uygulama |
|---|---|
| Karar motoru | `api/src/mi_api/predictions/decision.py`: maçtan önce yazılmış, değiştirilemez tahmin kaydından yedi karar üretir. Eşikler sabittir (aşağıda). Eşiği geçmeyen satıra **ELE** ve nedeni yazılır. |
| Direkt skor | Ortak skor dağılımının en olası skoru. |
| İkinci yarı | İlk yarı modelinin binom inceltmesinin tümleyeni (her gol `r` olasılıkla ilk yarıya, `1−r` olasılıkla ikinci yarıya düşer). Test: bağımsız Poisson türetmesiyle aynı sonucu veriyor. İY ve 2Y kararları yalnızca ilk yarı modeli o ligde testten geçtiyse verilir; geçmediyse iki satır da ELE. |
| A–N kapsamı | Her maç için bölüm bölüm "var / kısmi / veri yok" listesi. Durum maçın gerçek verisinden hesaplanır: geçmiş maç sayısı, dinlenme günü, hakem, xG kapsamı, ilk 11 bilgisi, kullanılan modeller. |
| Çapraz kontrol (L) | Gerçek özelliklerden yapılır. Aranan çelişkiler: form ile model ters, puan topluyor ama rakip gücüne göre zayıf, çok gol atıp çok yiyor, xG'nin çok üstünde gol, modeller arası ayrılık. Birden fazla çelişki varsa maç ELE'nir. |
| ELE kuralı (N) | Maç şu durumlarda ELE'nir: çekirdek veri eksik (her iki takımda en az 10 geçmiş maç yok), model güvenilirliği düşük, veri bayat, çelişki var ya da banko eşiği geçilmiyor. |
| API | `GET /v1/predictions/fixtures/{id}` ve `/v1/predictions?date=` yanıtında `decision` alanı. `GET /v1/predictions/upcoming` yanıtında karar özeti. Kararlar skor dağılımından çıktığı için `predictions.markets` (PRO/ELITE) hakkı gerekir; FREE'de kilitli. |
| Sonuç takibi | `GET /v1/predictions/performance → decisions`: her karar için "verilen / tutan" sayısı ve OYNA denen maç sayısı. Kararlar kayıttan aynı kodla yeniden üretilir; ELE satırları sayılmaz. Sonuçlanmış maçta karar kartı her satır için Tuttu/Tutmadı gösterir. |
| Web | Maç sayfasında karar kartı üstte ve yüzdesiz; A–N kapsamı açılır listede. Ayrıntılı olasılıklar "göster" altında kapalı durur. Ana sayfa kartlarında Banko, Skor, KG, Toplam gol, İY/2Y ve OYNA/ELE gösterilir. Başarı Oranı sayfasında "Karar kartının karnesi" bölümü var. |
| Kendini geliştirme (K) | `mi-ml retrain-all` ve `pipeline.auto_promote`. Haftada bir (pazartesi 04:41, Windows görevi `Futbol-egitim`) her lig yeni sonuçlarla yeniden eğitilir. Yeni sürüm sınavı geçerse şampiyon olur. Sınav: en az 100 test maçı, tekdüze tahminden iyi ve mevcut şampiyondan kötü değil. Terfi denetim kaydına (hash zinciri) `system.model_auto_promoted` olarak yazılır. Bellek 700 MB altındaysa o hafta atlanır. Elle çalıştırma: `futbol.ps1 egitim`. Günlük: `futbol.ps1 loglar egitim`. |

Karar eşikleri (arka planda; kullanıcıya gösterilmez):

| Karar | Eşik |
|---|---|
| Banko | En güçlü seçimin olasılığı ≥ %75 (1X2, çifte şans, alt/üst, KG arasından) |
| KG | Bir tarafın olasılığı ≥ %60 |
| Toplam gol | 2,5 çizgisinde bir tarafın olasılığı ≥ %60; olmazsa 1,5 Üst ya da 3,5 Alt ≥ %75 |
| Yarılar | Önce sonuç (1/X/2) ≥ %50; olmazsa 0,5 Üst ya da 1,5 Alt ≥ %68 |

## 2. Protokolün uygulanamayan bölümleri (veri yok)

Veri kaynağı football-data.org ücretsiz paketidir. Bu paket fikstür, skor, ilk yarı skoru, puan durumu ve
hakem adı verir. Aşağıdaki alanlar **veri yok** olarak işaretlenir ve kararlarda kullanılmaz:

| Bölüm | Neden yok |
|---|---|
| B. Oyuncu verileri | Oyuncu istatistiği, sakatlık ve ilk 11 kaynakta yok. |
| C. Taktik | Formasyon, PPDA, pres ve duran top verisi kaynakta yok. |
| E. Teknik direktör | Kaynakta yok. |
| G. Dış etkenler | Hakem adı var; hava, zemin, seyirci, kart ve penaltı eğilimi yok. |
| I. Haber araştırması | Haber ve kulüp açıklaması kaynağı bağlı değil. Otomatik haber taraması kaynakların kullanım koşullarına ve doğruluğuna bağlıdır; eklenmedi. |
| J. İleri istatistikler | xG, xPTS, PPDA vb. kaynakta yok. |
| M. Son kontrol | Tahmin 30 dakikada bir yeniden hesaplanıyor. Ancak resmî ilk 11, sakat/cezalı listesi ve oran hareketi verisi yok. Oranlar M-G2 onayına bağlı. |
| K. Bayesian / XGBoost | Eklenmedi. Gradyan artırma için LightGBM var; mevcut topluluk her eğitimde modelleri test edip zayıf olanı dışlıyor. |

Bu alanlar ücretli bir veri sağlayıcısıyla (M-G1 genişletmesi) doldurulabilir. Uydurma değer yazılmaz.

## 3. Dürüstlük

- "BANKO" etiketi kullanıcı isteğiyle kullanılıyor. Kartta yine de "hiçbir maç kesin değildir; kazanç garantisi yoktur" yazar (proje ilkesi).
- Kararlar maçtan önce yazılmış kayıttan üretilir. Karne yalnızca sonuçlanmış gerçek maçlardan hesaplanır.

## 4. Testler

- `api/tests/test_decision.py` (5 test):
  - Güçlü favoride yedi karar üretiliyor.
  - A–N kapsamı doğru işaretleniyor ve kararlarda yüzde yok.
  - İkinci yarı hesabı bağımsız Poisson türetmesiyle eşleşiyor.
  - ELE kuralları çalışıyor: geçmiş az, güvenilirlik düşük, dengeli maç, İY modeli yok, çekimser kayıt.
  - Çelişkiler maçı ELE'ttiriyor ve sonuç değerlendirmesi doğru.
- `test_predictions_api.py`: FREE'de karar kartı kilitli; karne yalnızca sonuçlanmış kayıttan sayılıyor.
- `test_coupons_api.py`: Yaklaşan maçlarda karar özeti yalnızca paket hakkıyla geliyor.
- `ml/tests/test_pipeline_db.py::test_auto_promote_self_improvement`: Sınav kuralları (örneklem, şampiyondan kötü) çalışıyor; terfi gerçekleşiyor, eski şampiyon emekliye ayrılıyor, denetim kaydı yazılıyor ve zincir sağlam kalıyor.
- Sonuçlar: API 218/218, ML 46/46.
