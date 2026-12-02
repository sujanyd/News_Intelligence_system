import { test, expect } from '@playwright/test'
import crypto from 'node:crypto'

const API_URL = (process.env.E2E_API_URL || 'http://127.0.0.1:8014').replace(/\/+$/, '')

// Pure JS RFC 6238 TOTP generator for verifying real Admin MFA in browser E2E
function generateTotp(base32Secret) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  const clean = base32Secret.toUpperCase().replace(/[^A-Z2-7]/g, '')
  let bits = ''
  for (const ch of clean) {
    bits += alphabet.indexOf(ch).toString(2).padStart(5, '0')
  }
  const bytes = []
  for (let i = 0; i + 8 <= bits.length; i += 8) {
    bytes.push(parseInt(bits.slice(i, i + 8), 2))
  }
  const key = Buffer.from(bytes)
  const counter = Math.floor(Date.now() / 1000 / 30)
  const buf = Buffer.alloc(8)
  buf.writeUInt32BE(Math.floor(counter / 0x100000000), 0)
  buf.writeUInt32BE(counter >>> 0, 4)
  const hmac = crypto.createHmac('sha1', key).update(buf).digest()
  const offset = hmac[hmac.length - 1] & 0x0f
  const code =
    (((hmac[offset] & 0x7f) << 24) |
      ((hmac[offset + 1] & 0xff) << 16) |
      ((hmac[offset + 2] & 0xff) << 8) |
      (hmac[offset + 3] & 0xff)) %
    1_000_000
  return String(code).padStart(6, '0')
}

test.describe('Parallax End-to-End Staging & Pre-Production Suite', () => {
  const runId = Date.now()
  const userAEmail = `e2e_user_a_${runId}@example.com`
  const userBEmail = `e2e_user_b_${runId}@example.com`
  const password = 'E2EStrongPassword123!'

  test('1. Public news intelligence navigation: Dashboard, Articles, Search, Stories, Sources, Comparisons, Reports', async ({ page }) => {
    await page.goto('/#/dashboard')
    await expect(page.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeVisible()
    await expect(page.getByText('Total articles')).toBeVisible()

    // Navigate to Articles & verify search/table rendering
    await page.locator('#nav-articles').click()
    await expect(page.getByRole('heading', { level: 1, name: 'Articles' })).toBeVisible()
    const searchInput = page.locator('input[type="search"], input[placeholder*="Search" i]').first()
    if (await searchInput.isVisible()) {
      await searchInput.fill('Energy')
    }

    // Stories, Sources, Comparisons, Reports
    await page.locator('#nav-stories').click()
    await expect(page.getByRole('heading', { level: 1, name: 'Stories' })).toBeVisible()

    await page.locator('#nav-sources').click()
    await expect(page.getByRole('heading', { level: 1, name: 'News Sources' })).toBeVisible()

    await page.locator('#nav-comparisons').click()
    await expect(page.getByRole('heading', { level: 1, name: 'Comparisons' })).toBeVisible()

    await page.locator('#nav-reports').click()
    await expect(page.getByRole('heading', { level: 1, name: 'Reports' })).toBeVisible()

    // Browser back button preserves navigation state
    await page.goBack()
    await expect(page.getByRole('heading', { level: 1, name: 'Comparisons' })).toBeVisible()
  })

  test('2. Registration, disabled Google OAuth, Workspace Collections, Persistence across Refresh, and Logout', async ({ page }) => {
    await page.goto('/#/register')
    await expect(page.getByRole('heading', { level: 1, name: 'Create Account' })).toBeVisible()

    // Google Sign-In button must stay hidden while unconfigured
    await expect(page.getByText(/Sign up with Google/i)).toHaveCount(0)

    await page.locator('#register-name').fill('E2E Analyst A')
    await page.locator('#register-email').fill(userAEmail)
    await page.locator('#register-password').fill(password)
    await page.getByRole('button', { name: 'Complete Registration' }).click()

    // Redirected to Personal Research Workspace
    await expect(page.getByRole('heading', { level: 1, name: 'Personal Research Workspace' })).toBeVisible()

    // Security check: refresh_token must NEVER be in localStorage
    const lsDump = await page.evaluate(() => JSON.stringify(localStorage))
    expect(lsDump).not.toContain('parallax_auth')

    // Create a private collection & verify persistence after browser reload
    await page.getByRole('button', { name: /Collections/i }).click()
    const collName = `E2E Binder ${runId}`
    await page.getByLabel('New Collection Name').fill(collName)
    await page.getByRole('button', { name: 'Create Folder' }).click()
    await expect(page.getByText(collName)).toBeVisible()

    await page.reload()
    await expect(page.getByRole('heading', { level: 1, name: 'Personal Research Workspace' })).toBeVisible()
    await page.getByRole('button', { name: /Collections/i }).click()
    await expect(page.getByText(collName)).toBeVisible()

    // Normal USER cannot access Admin Portal
    await page.goto('/#/admin')
    await expect(page.getByText('Restricted Area')).toBeVisible()
  })

  test('3. Cross-user data isolation (User B cannot see User A resources), bookmarks, password reset & email verify contracts', async ({ request }) => {
    // Register & login User B
    const regB = await request.post(`${API_URL}/api/v1/auth/register`, {
      data: { email: userBEmail, password, display_name: 'E2E Analyst B' },
    })
    expect(regB.status()).toBe(201)

    const loginB = await request.post(`${API_URL}/api/v1/auth/login`, {
      data: { email: userBEmail, password },
    })
    expect(loginB.status()).toBe(200)
    const tokenB = (await loginB.json()).access_token
    const headersB = { Authorization: `Bearer ${tokenB}` }

    // User B sees zero collections from User A
    const collsB = await request.get(`${API_URL}/api/v1/workspace/collections`, { headers: headersB })
    expect(collsB.status()).toBe(200)
    expect(await collsB.json()).toEqual([])

    // User B is blocked from Admin APIs and operational ingestion
    expect((await request.get(`${API_URL}/api/v1/admin/overview`, { headers: headersB })).status()).toBe(403)
    expect((await request.post(`${API_URL}/api/v1/ingestion/run`, { headers: headersB, data: {} })).status()).toBe(403)

    // Bookmarking an existing article works and isolates to User B
    const arts = await (await request.get(`${API_URL}/api/v1/articles?limit=1`)).json()
    if (Array.isArray(arts) && arts.length > 0) {
      const bm = await request.post(`${API_URL}/api/v1/workspace/bookmarks`, {
        headers: headersB,
        data: { article_id: arts[0].id },
      })
      expect(bm.status()).toBe(201)
    }

    // Email verification & password reset honest contract when SMTP unconfigured
    const forgot = await request.post(`${API_URL}/api/v1/auth/forgot-password`, {
      data: { email: userBEmail },
    })
    expect(forgot.status()).toBe(200)
    const forgotJson = await forgot.json()
    expect(forgotJson.dev_reset_token).toBeUndefined()

    const resend = await request.post(`${API_URL}/api/v1/auth/resend-verification`, { headers: headersB })
    expect([200, 503]).toContain(resend.status())

    // Logout-all revokes session immediately (session expiration / revocation)
    expect((await request.post(`${API_URL}/api/v1/auth/logout-all`, { headers: headersB })).status()).toBe(200)
    expect((await request.get(`${API_URL}/api/v1/auth/me`, { headers: headersB })).status()).toBe(401)
  })

  test('4. Admin login, TOTP MFA enrollment & challenge, live Admin Dashboard telemetry, and Audit Logs', async ({ page, request }) => {
    const adminEmail = process.env.E2E_ADMIN_EMAIL
    const adminPassword = process.env.E2E_ADMIN_PASSWORD
    test.skip(!adminEmail || !adminPassword, 'Set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD to run Admin MFA journey.')

    // Enroll MFA via API on our isolated E2E admin account, then verify full UI MFA challenge
    const loginRes = await request.post(`${API_URL}/api/v1/auth/login`, {
      data: { email: adminEmail, password: adminPassword },
    })
    expect(loginRes.status()).toBe(200)
    const adminToken = (await loginRes.json()).access_token
    const setupRes = await request.post(`${API_URL}/api/v1/auth/mfa/setup`, {
      headers: { Authorization: `Bearer ${adminToken}` },
    })
    expect(setupRes.status()).toBe(200)
    const { secret } = await setupRes.json()
    const enableRes = await request.post(`${API_URL}/api/v1/auth/mfa/enable`, {
      headers: { Authorization: `Bearer ${adminToken}` },
      data: { code: generateTotp(secret) },
    })
    expect(enableRes.status()).toBe(200)

    // Now sign in via browser UI -> must prompt for 6-digit MFA code
    await page.goto('/#/login')
    await page.locator('#login-email').fill(adminEmail)
    await page.locator('#login-password').fill(adminPassword)
    await page.locator('#main-content-area').getByRole('button', { name: 'Sign In' }).click()

    await expect(page.getByText('Two-Factor Authentication')).toBeVisible()
    await page.locator('#login-mfa-code').fill(generateTotp(secret))
    await page.getByRole('button', { name: 'Verify Code' }).click()

    // Land on Administration Portal with live runtime telemetry
    await expect(page.getByRole('heading', { level: 1, name: 'Administration Portal' })).toBeVisible()
    await expect(page.getByText('Live Runtime Infrastructure')).toBeVisible()

    // Switch to Users and Audit Logs tabs
    await page.getByRole('button', { name: /Users \(/i }).click()
    await expect(page.getByText(adminEmail)).toBeVisible()

    await page.getByRole('button', { name: 'Audit Logs' }).click()
    await expect(page.getByRole('heading', { name: 'Security Audit Ledger' })).toBeVisible()
  })

  test('5. Mobile responsiveness (390x844 viewport) and sidebar drawer navigation', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/#/dashboard')
    await expect(page.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeVisible()

    // Open mobile sidebar drawer and navigate to Articles
    await page.getByLabel('Toggle navigation menu').click()
    await expect(page.locator('.app-sidebar.mobile-open')).toBeVisible()
    await page.locator('#nav-articles').click()
    await expect(page.getByRole('heading', { level: 1, name: 'Articles' })).toBeVisible()
  })
})
