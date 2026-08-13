import { test, expect } from './support/fixtures'

test.describe('Tasks page', () => {
  test('renders calendar header with view toggle including Board', async ({ authedPage: page }) => {
    await page.goto('/tasks')
    await expect(page.getByRole('button', { name: /Today/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Week/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Month/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /Board/ })).toBeVisible()
  })

  test('Board view renders without crashing', async ({ authedPage: page }) => {
    await page.goto('/tasks')
    await page.getByRole('button', { name: /Board/ }).click()
    // Board has columns — at minimum we should see a container with status labels
    // (Done / In Progress / Todo). Match on any of the common kanban labels.
    await expect(
      page.getByText(/Done|To do|Todo|In Progress|Pending/i).first(),
    ).toBeVisible({ timeout: 10_000 })
  })
})
