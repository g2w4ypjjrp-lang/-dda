# Faz 4 — Nesine entegrasyonu araştırması, karar motoru v3, kupon ve başarı testi (2026-12)

Kullanıcı isteği: "PHASE 4 – Elite Prediction Accuracy, Nesine Integration & Coupon Intelligence".
İstek iki iş içeriyordu:
1. Önce Nesine'nin resmî ve izinli erişim yollarını araştırmak; CAPTCHA, oturum güvenliği ve kullanım koşullarını aşmamak.
2. Sonra izin verilen yöntemlerle gerçek kod geliştirmek.

## 1. Araştırma: Nesine'ye erişim (2026-12-01)

| Bulgu | Kaynak |
|---|---|
| Nesine'nin herkese açık, belgelenmiş bir **geliştirici/veri API'si yok**. | Web araması; Nesine yardım ve uygulama sayfalarında API duyurusu yok. |
| Forumlarda dolaşan `bulten.nesine.com/api/...` uç noktaları **belgelenmemiş, iç uç noktalar**. | R10.net forum konuları (2019–2021). |
| `robots.txt`, oran bülteni, API ve istatistik sunucularını otomatik erişime **kapatıyor**: `bulten`, `api`, `gw`, `istatistik`, `statistics`, `hazirkupon`, `ls`, `rt` ve diğer `*.nesine.com` alt alan adları. Hesap ve kupon yolları da kapalı: `/Account`, `/auth`, `/Hesabim`, `/kuponlarim`, `/kuponlarim/iddaa-kayitli-kupon`, `/SporToto/AddCoupon.aspx`, `/KuponSistem.aspx`. | https://www.nesine.com/robots.txt |
| `llms.txt`, genel sayfaların ve `/yardim` içeriğinin **dil modellerince okunmasına** izin veriyor. Bu bir veri ya da oran lisansı değildir; robots.txt'teki API kapatmalarını kaldırmaz. | https://www.nesine.com/llms.txt |
| Kupon paylaşımı yalnızca Nesine içindeki **Kupondaş** özelliğiyle yapılıyor. Dışarıdan kupon **içe aktarma ya da kaydetme** yöntemi belgelenmemiş. | https://www.nesine.com/yardim/hizmetler/259/kupondas |
| Kullanım koşulları sayfası da robots.txt'te kapalı; içeriği otomatik olarak incelenemedi. | robots.txt (`/General/KullanimSartlari.aspx`) |
| Üçüncü taraf "iddaa oranları" servisleri var (ör. NosyAPI). Bazı sayfalarında hizmetin devre dışı bırakıldığı yazıyor; lisans durumu doğrulanamadı. | nosyapi.com |

**Sonuç:** Nesine'den otomatik maç ya da oran çekmek, Nesine hesabına bağlanmak veya kupon aktarmak için izinli, desteklenen bir yöntem yok. Bu yüzden bunlar yapılmadı. Bu kararın gerekçesi Nesine'nin kendi `robots.txt` kuralları ve isteğin kendi koşuludur ("resmî olarak desteklenmeyen özel API uç noktalarını izinsiz kullanma").

**Hukuki not:** Türkiye'de spor bahsi yalnızca lisanslı kuruluşlarca sunulabilir. Üçüncü taraf bir sitenin kullanıcı adına kupon iletmesi veya bahis aracılığı yapması ayrı izin ve hukuk değerlendirmesi gerektirir (M-G4). Bu sitenin ilkesi zaten "gerçek bahis yapmaz, aracılık etmez".

## 2. Yapılanlar (izinli yöntemlerle)

| İstek | Uygulama |
|---|---|
| Doğrudan karar: banko, net skor, İY skoru, İY sonucu, 2Y beklentisi, KG, alt/üst, en güçlü bahis, risk, gerekçe | Karar motoru **sürüm 3** (`decision.py`). Kararlar: maç sonucu (1/X/2), direkt skor ve iki alternatif skor (en olası üç skor), ilk yarı skoru, en güçlü bahis (banko olmasa da), risk seviyesi (DÜŞÜK / ORTA / YÜKSEK). Güçlü tercih yoksa banko zorlanmaz: ELE ve nedeni yazılır. |
| Çoklu senaryo simülasyonu | Aynı ortak dağılımdan **kesin koşullu hesap** (sonucu, binlerce Monte Carlo denemesinin varacağı sonuçla aynıdır). Hesaplanan senaryolar: ilk yarı golsüz biterse; ilk yarıda 2+ gol olursa; favori ilk yarıda geriye düşerse. Sonuçlar sözle verilir. Kırmızı kart, penaltı, oyuncu eksikliği, taktik ve hava **simüle edilmedi** (veri yok) ve bu kartta açıkça yazar. |
| Model çatışma denetimi | Her modelin favorisi, test başarısına göre ağırlığı, modeller arası en büyük fark → çatışma düzeyi (düşük / orta / yüksek) ve açıklama. |
| Gerçek başarı testi | Eğitimde **hiç görülmemiş test döneminde**, walk-forward yöntemiyle ölçülür: doğru skor Top-1 ve Top-3, KG, 2.5 alt/üst. Ayrıca 1X2 isabeti, Brier ve log loss. Canlı tahminlerde ise her maç sonrası incelemeyle maç sonucu, Top-1 ve Top-3 skor, İY skoru, en güçlü bahis, banko, aday, KG, İY, 2Y ve toplam gol tek tek sayılır (lig ve senaryo bazında). Başarı Oranı sayfasında "Gerçek başarı testi" ve "Karar kartının karnesi" bölümleri. |
| Kupon oluşturucu + Nesine oranları | Kupondaki her seçime **Nesine'de gördüğünüz oranı elle girebilirsiniz**. Hesaplananlar: toplam oran, modelin adil oranı, seçim başına "piyasa mı model mi daha iyimser" yorumu, aynı maçtan bağımlı seçim uyarısı. Kaynak "kullanıcı girişi" olarak yazılır ve oranlar kayıtla birlikte saklanır (değiştirilemez). |
| Kupon aktarımı | **Otomatik değil.** Kupon kartında nedeni ve elle adımlar yazar; "Kupon listesini kopyala" düğmesi var. Şifre, SMS, MFA veya çerez hiçbir zaman istenmez ya da saklanmaz. Site bahis yapmaz. |
| Kupon doğrulama | Mevcut: maç başlamış mı, tahmin güncel mi, aynı seçim iki kez var mı, aynı maçtan birden fazla seçim var mı. Toplam oran çarpımla hesaplanır. Oranların Nesine'de hâlâ geçerli olup olmadığı doğrulanamaz (bağlantı yok) ve bu açıkça yazılır. |
| Sermaye koruma | Mevcut ilkeler korunur: sanal portföy, kayıp sınırları, kazanç garantisi yok, yüksek oran "güvenli" diye etiketlenmez, kayıp telafisi önerilmez. |
| Sürekli öğrenme | Faz 2'deki döngü (sonuç → inceleme → hafıza → haftalık yeniden eğitim → sınav). Yeni karar sürümünün kararları da incelemeye yazılır. |

## 3. İstenen rapor

1. **Nesine'den kaç lig ve kaç maç alınabiliyor?** 0. İzinli bir erişim yöntemi yok (bkz. §1). Sitenin maç kaynağı football-data.org ücretsiz paketidir: 12 yarışma tanımlı, 9'u takipte.
2. **Hangi veri türleri alınabiliyor?** Nesine'den hiçbiri. Mevcut kaynaktan: fikstür, 90' ve ilk yarı skoru, puan durumu, hakem adı.
3. **Hangi bahis oranları erişilebilir?** Otomatik olarak hiçbiri. Kullanıcı Nesine'de gördüğü oranları kupona elle girebilir.
4. **Geçmiş oranlara erişim var mı?** Hayır. ROI ve CLV bu yüzden hesaplanmıyor. Lisanslı bir oran sağlayıcısı M-G2 onayıyla eklenebilir.
5. **Nesine hesabı bağlantısı teknik olarak mümkün mü?** Desteklenen bir yöntem yok. Hesap yolları robots.txt'te kapalı ve OAuth gibi resmî bir bağlantı arayüzü bulunamadı.
6. **Kupon Nesine'ye aktarılabiliyor mu?** Hayır. Belgelenmiş bir aktarım yöntemi yok; kupon Nesine'de elle oluşturulur.
7. **Kupon kaydedilebiliyor mu?** Bu sitede evet (değiştirilemez kayıt, girilen oranlarla birlikte). Nesine'ye otomatik olarak hayır.
8. **Tamamlanan özellikler:** §2'deki tablo.
9. **Teknik veya hukuki nedenle yapılamayanlar:**
   - Nesine maç, oran, hesap ve kupon entegrasyonu (robots.txt ve resmî arayüz yokluğu; ayrıca bahis aracılığının hukuki boyutu).
   - Canlı maçlar (ücretsiz pakette kapalı).
   - Korner ve kart pazarları (veri yok).
   - Oyuncu etkisi ve taktik eşleşme motoru (oyuncu ve taktik verisi yok).
   - Hava ve saha koşulları (veri yok).
   - ROI ve CLV (oran verisi yok).
10. **Test sonuçları:**
    - Otomatik testler: API 222, ML 50 ve E2E testlerinin hepsi geçti.
    - Model başarısı: Canlı karne maçlar sonuçlandıkça dolar. Eğitimdeki görülmemiş test dönemi Top-1 ve Top-3 skor isabeti, modeller bir sonraki yeniden eğitimde (`futbol.ps1 egitim` ya da pazartesi otomatik) hesaplanıp Başarı Oranı sayfasında lig bazında görünür. Gerçek veriyle ölçülmeden önce rakam verilmez.

## 4. Kullanıcının karar vermesi gerekenler

- **Nesine ile resmî iletişim:** Veri lisansı ya da iş ortaklığı için Nesine destek adresine (llms.txt: destek@nesine.com) başvurulabilir. Resmî izin gelirse entegrasyon izinli yöntemle kurulabilir.
- **M-G2 (oran verisi):** Lisanslı bir oran sağlayıcısı seçilirse ROI, CLV ve piyasa karşılaştırması otomatikleşir.
- **M-G4 (hukuk):** Bahis şirketi oranlarının yayımlanması ve kupon iletimi için hukuk görüşü alınmalı.
