import { expect, test } from "@playwright/test";

import { expectAccessible } from "./a11y";
import { grantPlan } from "./support";

const PASSWORD = "E2e-Guclu-Parola-2026";

test("kupon merkezi: giriş → kupon oluştur → kaydet → geçmiş", async ({ page }) => {
  await page.goto("/kuponlar");
  await expect(page.getByText("Kupon oluşturmak için giriş yapın")).toBeVisible();

  const email = `kupon-${Date.now()}@ornek.com`;
  const reg = await page.request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, display_name: "Kupon Test", accept_terms: true },
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(reg.status()).toBe(202);
  grantPlan(email, "PRO"); // kupon oluşturucu PRO paketinde
  await page.goto("/giris?next=/kuponlar");
  await page.getByLabel("E-posta").fill(email);
  await page.getByLabel("Parola").fill(PASSWORD);
  await page.getByRole("button", { name: "Giriş yap" }).click();
  await expect(page.getByRole("heading", { name: "Model tabanlı kupon oluşturucu" })).toBeVisible();

  // Hedef kazanç modu (varsayılan): 50 ₺ → 1.000 ₺ = 20 kat; sonuç ya özet ya da açıklamalı uyarı.
  await expect(page.getByRole("tab", { name: "Hedef kazanç" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "20 kat" }).click();
  await expect(page.getByText(/Hedef oran 20\.00/)).toBeVisible();
  await page.getByRole("button", { name: "7 gün" }).click();
  await page.getByRole("button", { name: "Kupon oluştur" }).click();
  await expect(page.getByText("Olası sanal dönüş").or(page.getByRole("alert").filter({ hasText: /tarandı|maç yok|uygun/ }))).toBeVisible();
  await expectAccessible(page, "kupon hedef kazanç");

  // Demo verisinde hangi profilin uygun maç bulacağı modele bağlı: sırayla dene.
  let found = false;
  await page.getByRole("tab", { name: "Risk profili" }).click();
  for (const day of ["Bugün", "3 gün"]) {
    await page.getByRole("button", { name: day, exact: true }).click();
    for (const profile of ["Dengeli", "Yüksek risk", "Düşük risk"]) {
      await page.getByText(profile, { exact: true }).click();
      // Önceki denemenin sonucu ekranda kalır: bu denemenin cevabını bekle, sonra oku.
      const answered = page.waitForResponse((r) => r.url().includes("/v1/coupons/generate"));
      await page.getByRole("button", { name: "Kupon oluştur" }).click();
      await answered;
      const ok = page.getByRole("heading", { name: "Önerilen kupon" });
      const err = page.getByRole("alert").filter({ hasText: /tarandı|maç yok/ });
      await expect(ok.or(err)).toBeVisible();
      if (await ok.isVisible()) { found = true; break; }
    }
    if (found) break;
  }
  test.skip(!found, "Demo verisinde bu profillere uygun yayımlanmış tahmin yok");

  await expect(page.getByText("Birleşik olasılık", { exact: true })).toBeVisible();
  await expect(page.getByText("Simülasyon doğruladı")).toBeVisible();
  await expect(page.getByText(/beklenen değer \(EV\) hesaplanmaz/)).toBeVisible();
  await page.getByRole("button", { name: "Kuponu kaydet" }).click();
  await expect(page.getByRole("button", { name: "Kaydedildi" })).toBeVisible();
  await expect(page.getByText("Bekliyor").first()).toBeVisible();
});
