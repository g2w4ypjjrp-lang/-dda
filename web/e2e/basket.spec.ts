import { expect, test } from "@playwright/test";

import { expectAccessible } from "./a11y";
import { grantPlan } from "./support";

const PASSWORD = "E2e-Guclu-Parola-2026";

test("maç sayfasından kupona ekle → seçimlerim → birleşik olasılık → kaydet", async ({ page }) => {
  await page.goto("/");
  const origin = new URL(page.url()).origin;
  const email = `sepet-${Date.now()}@ornek.com`;
  expect((await page.request.post("/v1/auth/register", { data: { email, password: PASSWORD, display_name: "Sepet Test", accept_terms: true }, headers: { Origin: origin } })).status()).toBe(202);
  grantPlan(email, "PRO");
  expect((await page.request.post("/v1/auth/login", { data: { email, password: PASSWORD }, headers: { Origin: origin } })).status()).toBe(200);

  // Oturum dayanıklılığı (kullanıcı: "site atıyor"): sunucu oturum sorgusuna iki kez 503 dönse de
  // (yeniden başlatma/yoğunluk) kullanıcı çıkmış sayılmaz; giriş sayfasına atılmaz.
  let fails = 2;
  await page.route("**/v1/auth/me", (route) => (fails-- > 0 ? route.fulfill({ status: 503, contentType: "application/json", body: "{}" }) : route.continue()));
  await page.goto("/panel");
  await expect(page.getByRole("link", { name: /Sepet Test/ }).first()).toBeVisible({ timeout: 20_000 });
  await expect(page).toHaveURL(/\/panel$/);
  expect(fails).toBeLessThan(0);
  await page.unroute("**/v1/auth/me");

  // Ana sayfa: her maç bir kart — skor tahmini + banko / tercih; "Sadece banko" filtresi.
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Maçlar ve tahminler" })).toBeVisible();
  await page.getByRole("button", { name: "Tahmini gör" }).first().click();
  await expect(page.getByText(/^Skor tahmini \d+-\d+$/).first()).toBeVisible();
  await expectAccessible(page, "ana sayfa: açılmış tahmin kartı");
  await page.getByRole("button", { name: "Sadece banko" }).click();
  await expect(page.getByRole("button", { name: "Sadece banko" })).toHaveAttribute("aria-pressed", "true");
  await expectAccessible(page, "ana sayfa: maç listesi");
  await page.getByRole("button", { name: "Tümü" }).click();

  // Yayımlanmış tahmini olan, başlamamış bir maç bul (demo verisi).
  let fixtureId: number | null = null;
  for (const offset of [0, 1]) {
    const day = new Date(Date.now() + offset * 86_400_000).toLocaleDateString("en-CA", { timeZone: "Europe/Istanbul" });
    const items = (await (await page.request.get(`/v1/predictions?date=${day}`)).json()).items as { fixture_id: number; status: string; kickoff_at: string }[];
    const hit = items.find((p) => p.status === "published" && Date.parse(p.kickoff_at) > Date.now() + 15 * 60_000);
    if (hit) { fixtureId = hit.fixture_id; break; }
  }
  test.skip(fixtureId === null, "Demo verisinde başlamamış yayımlanmış tahmin yok");

  await page.goto(`/maclar/${fixtureId}`);
  // A–Z karar kartı (yüzdesiz) önce gelir; ayrıntılı olasılıklar isteğe bağlı açılır.
  await expect(page.getByText("Karar kartı")).toBeVisible();
  await expect(page.getByText("Direkt maç skoru")).toBeVisible();
  await page.getByText("Araştırma kapsamı (A–N)").click();
  await expect(page.getByText("Oyuncu verileri")).toBeVisible();
  await page.getByText(/Ayrıntılı analiz/).click();
  await expect(page.getByText("Olasılık dağılımı")).toBeVisible();
  // İY modeli demo verisinde kalibrasyon kapısını geçmezse neden açıkça yazılır; geçerse İY bölümü görünür.
  await expect(page.getByTestId("first-half").or(page.getByTestId("first-half-unavailable"))).toBeVisible();

  await page.getByRole("button", { name: "Maç sonucu: 1 kupona ekle" }).click();
  await page.getByRole("button", { name: "2.5 Üst kupona ekle" }).click();
  await expect(page.getByRole("button", { name: "2.5 Üst kupondan çıkar" })).toBeVisible();

  await page.getByRole("link", { name: "Kupon Oluştur" }).first().click();
  const basket = page.getByTestId("basket");
  await expect(basket.getByText("Kupona eklenenler (2)")).toBeVisible();
  await expect(basket.getByRole("heading", { name: "Seçimlerimin birleşik olasılığı" })).toBeVisible();
  await expect(basket.getByText("Simülasyon doğruladı")).toBeVisible();
  await basket.getByRole("button", { name: "Kuponu kaydet" }).click();
  await expect(basket.getByRole("button", { name: "Kaydedildi" })).toBeVisible();
  await expect(page.getByText("2 seçim").first()).toBeVisible(); // Kuponlarım geçmişi
});
