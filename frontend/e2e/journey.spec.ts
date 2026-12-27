import { expect, test, type Page } from '@playwright/test'

const password = 'a-long-test-password'

async function register(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'Create an account' }).click()
  await page.getByLabel('Name').fill('Robin Okafor')
  await page.getByLabel('Email').fill(`e2e-${crypto.randomUUID()}@example.com`)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome, Robin' })).toBeVisible()
}

async function deleteAccount(page: Page) {
  await page.goto('/settings')
  await page.getByRole('button', { name: 'Delete account' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Password').fill(password)
  await dialog.getByRole('button', { name: 'Delete account' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
}

const TIDES = `# Tides

Tides are caused by the gravitational pull of the Moon and the Sun. A spring tide happens when the Sun, the Moon and the Earth line up.

## History

Isaac Newton explained the tides in 1687.
`

test('add a document, ask about it, follow the citation and manage memories', async ({ page }) => {
  await register(page)

  await test.step('upload', async () => {
    await page.getByLabel('Choose files to add').setInputFiles({ name: 'tides.md', mimeType: 'text/markdown', buffer: Buffer.from(TIDES) })
    await page.getByRole('navigation', { name: 'Main' }).first().getByRole('link', { name: 'My Knowledge' }).click()
    await page.getByRole('link', { name: 'Tides' }).click()
    await expect(page.getByRole('tab', { name: 'Text' })).toBeVisible()
    await expect(page.getByText('gravitational pull').first()).toBeVisible()
  })

  await test.step('the same file again is recognised', async () => {
    await page.goto('/knowledge')
    await page.getByRole('button', { name: 'Add documents' }).click()
    await page.getByLabel('Choose files to add').setInputFiles({ name: 'copy.md', mimeType: 'text/markdown', buffer: Buffer.from(TIDES) })
    await expect(page.getByRole('link', { name: 'Open it' })).toBeVisible()
    await page.keyboard.press('Escape')
  })

  await test.step('ask from the palette', async () => {
    await page.keyboard.press('Control+k')
    await page.getByRole('combobox', { name: 'Find or ask' }).fill('What causes tides?')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('article')).toContainText('Moon')
    await page.getByRole('button', { name: /^Source 1/ }).first().click()
    const source = page.getByRole('complementary', { name: 'Source 1' })
    await expect(source).toContainText('gravitational pull')
    await source.getByRole('link', { name: 'Open it in the document' }).click()
    await expect(page).toHaveURL(/passage=/)
  })

  await test.step('an unknown answer is not invented', async () => {
    await page.goto('/assistant')
    await page.getByLabel('Your question').fill('Who won the 1998 World Cup?')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('article')).toContainText('Nothing you have saved')
  })

  await test.step('edit and delete a memory', async () => {
    await page.goto('/memory')
    await page.getByRole('button', { name: 'Add a memory' }).click()
    await page.getByLabel('What should be remembered?').fill('The harbour floods twice a year.')
    await page.getByRole('dialog').getByRole('button', { name: 'Add memory' }).click()
    const card = page.getByRole('article').filter({ hasText: 'harbour' })
    await card.getByRole('button', { name: 'Edit' }).click()
    await page.getByLabel('What should be remembered?').fill('The harbour floods three times a year.')
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(card).toContainText('three times')
    await card.getByRole('button', { name: 'Delete' }).click()
    await page.getByRole('button', { name: 'Delete memory' }).click()
    await expect(card).toHaveCount(0)
  })

  await test.step('explore the graph', async () => {
    await page.goto('/graph')
    await page.getByLabel('Find a concept or name').fill('Isaac')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('complementary', { name: 'Details' })).toContainText('Isaac Newton')
  })

  await test.step('the session survives a reload', async () => {
    await page.reload()
    await expect(page.getByRole('complementary', { name: 'Details' })).toBeVisible()
  })

  await deleteAccount(page)
})

test('contradictions can be settled', async ({ page }) => {
  await register(page)
  for (const [i, year] of ['1958', '1962'].entries()) {
    await page.goto('/knowledge?new=note')
    await page.getByLabel('Title').fill(`Source ${i + 1}`)
    await page.getByRole('textbox', { name: 'Note' }).fill(`The perceptron was introduced by Frank Rosenblatt in ${year}. It is an early neural network.`)
    await page.getByRole('button', { name: 'Save note' }).click()
    await expect(page.getByRole('link', { name: `Source ${i + 1}` })).toBeVisible()
    await expect(page.getByText('Reading and connecting it')).toHaveCount(0)
  }
  await page.goto('/discoveries?tab=contradictions')
  await expect(page.getByText('Different figures: 1958 against 1962').or(page.getByText('Different figures: 1962 against 1958'))).toBeVisible()
  await page.getByRole('button', { name: 'Keep the first' }).click()
  await expect(page.getByRole('heading', { name: 'Your sources agree' })).toBeVisible()
  await deleteAccount(page)
})
