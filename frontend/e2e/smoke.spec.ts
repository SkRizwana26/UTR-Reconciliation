import { test, expect } from '@playwright/test';

test('navigates primary routes cleanly', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();

  const nav = page.getByRole('navigation', { name: 'Main Navigation' });
  await nav.getByRole('link', { name: 'New Reconciliation' }).click();
  await expect(page.getByRole('heading', { name: 'New Reconciliation' })).toBeVisible();
  await expect(page.getByText('Step 1: File Upload')).toBeVisible();

  await nav.getByRole('link', { name: 'Reconciliation History' }).click();
  await expect(page.getByRole('heading', { name: 'Reconciliation History' })).toBeVisible();

  await nav.getByRole('link', { name: 'Reports' }).click();
  await expect(page.getByRole('heading', { name: 'Reports' })).toBeVisible();

  await nav.getByRole('link', { name: 'Settings' }).click();
  await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible();

  await nav.getByRole('link', { name: 'Help & Documentation' }).click();
  await expect(page.getByRole('heading', { name: 'Help & Documentation' })).toBeVisible();
});
