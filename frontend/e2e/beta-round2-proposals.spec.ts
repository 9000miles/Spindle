import { test, expect, type Page } from '@playwright/test'
import path from 'node:path'

const EVIDENCE = path.join(process.env.TEMP!, 'spindle-beta-user', 'workspace', 'evidence')
const PROJECT = 'mxif1wqt'
const BAD = 'prop_2f8b5e7b1a4996cf'
const GOOD = 'prop_ba169023a47d42f6'

async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(EVIDENCE, `beta2-${name}.png`), fullPage: true })
}

test.describe.serial('round2: proposal confirmation loop', () => {
  test('list shows two pending proposals', async ({ page }) => {
    await page.goto(`/projects/${PROJECT}/proposals`)
    await page.waitForLoadState('networkidle')
    await expect(page.locator(`a[href="/projects/${PROJECT}/proposals/${BAD}"]`)).toBeVisible({ timeout: 15000 })
    await expect(page.locator(`a[href="/projects/${PROJECT}/proposals/${GOOD}"]`)).toBeVisible({ timeout: 15000 })
    await shot(page, '01-proposals-list')
  })

  test('bad proposal: confirm shows failure, no half-applied framework', async ({ page }) => {
    await page.goto(`/projects/${PROJECT}/proposals/${BAD}`)
    await page.waitForLoadState('networkidle')
    await expect(page.getByRole('button', { name: '批准并应用' })).toBeVisible({ timeout: 15000 })
    await shot(page, '02-bad-proposal-detail')
    await page.getByRole('button', { name: '批准并应用' }).click()
    await page.waitForTimeout(4000)
    await shot(page, '03-bad-proposal-after-confirm')
    const body = await page.locator('body').innerText()
    console.log('===BAD_AFTER===')
    console.log(body.slice(0, 3000))
  })

  test('good proposal: confirm applies framework', async ({ page }) => {
    await page.goto(`/projects/${PROJECT}/proposals/${GOOD}`)
    await page.waitForLoadState('networkidle')
    await expect(page.getByRole('button', { name: '批准并应用' })).toBeVisible({ timeout: 15000 })
    await shot(page, '04-good-proposal-detail')
    await page.getByRole('button', { name: '批准并应用' }).click()
    await page.waitForTimeout(4000)
    await shot(page, '05-good-proposal-after-confirm')
    const body = await page.locator('body').innerText()
    console.log('===GOOD_AFTER===')
    console.log(body.slice(0, 3000))
  })

  test('chat shows roles and @ works after framework applied', async ({ page }) => {
    await page.goto(`/projects/${PROJECT}`)
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(2000)
    await shot(page, '06-chat-after-apply')
    const atBtn = page.getByRole('button', { name: '@' })
    const hasAt = await atBtn.isVisible().catch(() => false)
    console.log('===AT_VISIBLE===' + hasAt)
    if (hasAt) {
      await atBtn.click()
      await page.waitForTimeout(800)
      await shot(page, '07-mention-after-apply')
    }
    const body = await page.locator('body').innerText()
    console.log('===CHAT_BODY===')
    console.log(body.slice(0, 3000))
  })

  test('org page shows roles', async ({ page }) => {
    await page.goto(`/projects/${PROJECT}/org`)
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(1000)
    await shot(page, '08-org-page')
    const body = await page.locator('body').innerText()
    console.log('===ORG===')
    console.log(body.slice(0, 3000))
  })
})

