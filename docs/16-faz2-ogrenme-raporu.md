# Faz 2 — Kendini geliştiren, takımları tanıyan futbol zekâ motoru (2026-12)

Kullanıcı isteği: "PHASE 2 – Advanced Autonomous Learning & Team Intelligence". İstenenler:
- takım, oyuncu, teknik direktör ve lig hafızası,
- senaryo öğrenme ve benzer maç bulucu,
- hata analizi ve otomatik öğrenme döngüsü,
- güvenli model güncellemesi, raporlar,
- BANKO / ADAY / ELE kararı ve kısa gerekçe.

Bu rapor neyin **gerçekten** yapıldığını ve neyin yapılamadığını ayrı ayrı yazar.

## 1. Yapılanlar

| Modül | Uygulama | Nerede |
|---|---|---|
| Takım hafızası | Her takım için sürümlü profil. İç saha ve deplasman; ilk ve ikinci yarı gol atma/yeme; gol alışkanlıkları (KG, 2.5 üst, gol yememe, gol atamama); son 3 sezonun değişimi. | `ml/src/mi_ml/memory.py`, tablo `team_profiles` |
| Senaryo öğrenme | İlk yarıyı önde, iki farkla önde, berabere, geride ve iki farkla geride bitirince maçın nasıl bittiği. İlk yarıda gol yiyince ikinci yarıda gol atma. İlk yarıda gol atamayınca maçta gol atma. Rakip gücüne göre (maç öncesi Elo: güçlü / denk / zayıf). Dinlenme süresine göre (≤3, 4–6, 7+ gün). | aynı |
| Lig hafızası | Gol ortalaması; ev sahibi, beraberlik ve deplasman sayıları; ilk yarı gol payı; ligin skor koruma ve geri dönüş oranı (takım davranışının karşılaştırma tabanı). | tablo `league_profiles` |
| Davranış cümleleri | Yalnızca en az 8 örnek varsa ve lig ortalamasından belirgin fark varsa üretilir. Sayılarla yazılır (ör. "İlk yarıyı önde bitirdiği 14 maçın 12'sini kazandı"). Örnek metin gerçek takım bilgisi olarak kullanılmaz. | `memory.traits` |
| Hafızanın modele girmesi | Yeni sızıntısız özellikler: ilk ve ikinci yarı gol ortalamaları, öndeyken skor koruma, geri dönüş, berabere ilk yarı sonrası kazanma, güçlü ve zayıf rakibe karşı puan. LightGBM ve lojistik model bunları kullanır. Değerlendirme walk-forward ve zaman sıralı testtir. Haftalık yeniden eğitimde yeni sürüm sınavı geçerse devreye girer. | `ml/src/mi_ml/features.py` |
| Benzer maç bulucu | Her yeni tahminde geçmişteki en yakın 40 maç bulunur (güç farkı, form, gol, dinlenme, skor koruma ve geri dönüş). Gerçek sonuç sayımları değiştirilemez tahmin kaydına yazılır. Örneklem azsa ya da benzerlik zayıfsa "zayıf kanıt" denir. | `ml/src/mi_ml/similar.py`, `data_snapshot.similar` |
| Hata analizi | Her biten maçta, maçtan önceki son tahmin kaydı incelenir. Kararlar ve gerçek sonuç (ilk yarı, ikinci yarı, toplam) yazılır. Hatalar kategorilere ayrılır ve nedenleri yazılır: yanlış skor, KG, ilk yarı, ikinci yarı, toplam gol, maç sonucu, gol beklentisi, senaryo değerlendirmesi, beklenmeyen maç olayı, veri kalitesi. İnceleme bir kez yazılır ve değiştirilemez. | `ml/src/mi_ml/review.py`, tablo `ml_prediction_reviews` |
| Öğrenme döngüsü | Her 30 dakikada bir: sonuçları al → incele → hafızayı güncelle (6 saatte bir, yalnızca değişen profiller). Haftada bir: yeniden eğit → test et → başarılıysa yayınla. | `jobs.settle_all`, `retrain-all`, Windows görevleri `Futbol-tahmin` ve `Futbol-egitim` |
| Güvenli güncelleme | Her model sürümü numaralıdır ve değiştirilemez. Terfi sınavı: en az 100 test maçı, tekdüze tahminden iyi, şampiyondan kötü değil. Terfi denetim kaydına (hash zinciri) yazılır. Eski sürüme Model Lab'dan geri dönülür. Tahmin geçmişi, profiller ve incelemeler veritabanı tetikleyicisiyle korunur. Veritabanı her gün yedeklenir ve yedek doğrulanır. | `pipeline.auto_promote` |
| Kullanıcıya sonuç | Banko, direkt skor, KG, ilk yarı, ikinci yarı ve toplam gol tek tek gösterilir. **KARAR: BANKO / ADAY / ELE.** Kısa gerekçe kaynakları: form, güç farkı, benzer maçlar, takım hafızası. Yüzde gösterilmez. | `mi_api/predictions/decision.py` (sürüm 2), maç sayfası |
| Raporlar | Günlük, haftalık ve aylık rapor. Ölçülenler: karar isabetleri (banko, aday, skor, KG, İY, 2Y, toplam), lig bazında, senaryo bazında (ilk yarı durumu), en isabetli takımlar, hata kategorileri, Brier ve log loss. | `GET /v1/predictions/report`, Başarı Oranı sayfası |
| Takım davranış raporu | Her takım için otomatik profil sayfası. | `GET /v1/football/teams/{id}/profile`, `/takimlar/[id]` |

**Eşik düzeltmesi:** BANKO eşiği %75'ten %85'e çıkarıldı. Poisson tabanlı skor dağılımında "1.5 Üst" ve "3.5 Alt" gibi seçimler maçların yaklaşık %98'inde %75'i geçiyordu; bu durumda "banko" anlamsızlaşıyordu. %78–85 arası artık ADAY olarak ayrıca izleniyor ve sayılıyor.

## 2. Yapılamayanlar (veri yok)

Veri kaynağı football-data.org ücretsiz paketidir. Bu paket 90' skoru, ilk yarı skoru, tarih, takımlar ve hakem adı verir. Aşağıdakiler bu yüzden uygulanmadı; arayüzde "veri yok" olarak listelenir:

| İstenen | Neden yok |
|---|---|
| Oyuncu hafızası (xG, xA, pas, sakatlık, eksik oyuncu senaryoları) | Oyuncu ve kadro verisi kaynakta yok. |
| Teknik direktör hafızası ve senaryoları | Kaynakta yok. |
| Dakika bazlı senaryolar (ilk/son 15 dk, 60./70./80. dk, uzatmalar, ilk golü kim attı) | Gol dakikaları kaynakta yok. Yalnızca ilk yarı skoru var; senaryolar ilk yarı / maç sonu üzerinden kuruldu. |
| Hava, saha, rakım, seyahat, taraftar baskısı | Kaynakta yok. |
| Pres, kontra, savunmaya çekilen rakip gibi taktik eşleşmeler | Taktik veri yok. Rakip türü yalnızca güce (Elo) göre ayrılıyor. |
| Avrupa maçı sonrası, uzatmalı maç sonrası | Takip edilen ligler arasında Şampiyonlar Ligi var ve dinlenme günü buna göre hesaplanıyor; ayrıca etiketlenmedi. |
| ROI ve CLV | Oran verisi gerekir (M-G2). Gösterilmiyor. |
| Bivariate Poisson, XGBoost, CatBoost, Bayesian modeller | Eklenmedi. Gradyan artırma için LightGBM var. Yeni model ancak sınav kuralıyla eklenebilir. Windows sunucunun belleği de sınırlı. |
| Gölge modda canlı karşılaştırma | Aday modeller sitede tahmin yayımlamıyor. Karşılaştırma görülmemiş test döneminde yapılıyor (out-of-sample). Gölge tahminler ayrı bir tablo gerektirir; sonraki iş. |

## 3. Testler

- **ML (49):**
  - Senaryo özellikleri doğru hesaplanıyor ve geleceği görmüyor.
  - Hafıza gerçek sayımlardan oluşuyor, sürümlü ve değiştirilemez; veri değişmezse yeni sürüm yazılmıyor.
  - Benzer maç sonuçları tahmin kaydına yazılıyor.
  - İnceleme maç başına bir kez yazılıyor, değiştirilemiyor ve her hatanın nedeni yazılı.
  - Öğrenme döngüsü 6 saatlik sınıra uyuyor.
- **API (220):**
  - BANKO / ADAY / ELE kararı ve gerekçe üretiliyor; zayıf kanıt işaretleniyor.
  - Karne incelemelerden hesaplanıyor; rapor lig, senaryo ve hata bazında çalışıyor, ROI boş kalıyor.
  - Takım profili ucu çalışıyor ve kayıtlar değiştirilemiyor.
  - Güvenlik taraması yeni uçları kapsıyor.
- **E2E:** Takım sayfası erişilebilirlik taramasına eklendi.
