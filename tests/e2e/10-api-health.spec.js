// Direct backend probes — independent of the UI. Catches the kind of bug
// that breaks every agent at once (DB down, auth misconfigured, etc.).

import { test, expect, TEST_USER } from './support/fixtures'

const BACKEND = 'http://localhost:8000'

async function bearer(request) {
  const r = await request.post(`${BACKEND}/auth/login`, {
    data: TEST_USER,
    headers: { 'Content-Type': 'application/json' },
  })
  expect(r.ok()).toBeTruthy()
  return (await r.json()).access_token
}

test.describe('Backend API health', () => {
  test('Swagger /docs is reachable', async ({ request }) => {
    const r = await request.get(`${BACKEND}/docs`)
    expect(r.ok()).toBeTruthy()
  })

  test('POST /auth/login returns a token', async ({ request }) => {
    const r = await request.post(`${BACKEND}/auth/login`, {
      data: TEST_USER,
      headers: { 'Content-Type': 'application/json' },
    })
    expect(r.ok()).toBeTruthy()
    const body = await r.json()
    expect(body.access_token).toBeTruthy()
    expect(body.user.sso_subject).toBe('user1')
  })

  test('GET /auth/me with bearer works', async ({ request }) => {
    const token = await bearer(request)
    const r = await request.get(`${BACKEND}/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(r.ok()).toBeTruthy()
  })

  test('GET /chat-history/threads with bearer works', async ({ request }) => {
    const token = await bearer(request)
    const r = await request.get(`${BACKEND}/chat-history/threads`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(r.ok()).toBeTruthy()
  })

  test('GET /my-agents with bearer works', async ({ request }) => {
    const token = await bearer(request)
    const r = await request.get(`${BACKEND}/my-agents`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(r.ok()).toBeTruthy()
  })

  test('GET /rag-assistant/documents with bearer works', async ({ request }) => {
    const token = await bearer(request)
    const r = await request.get(`${BACKEND}/rag-assistant/documents`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(r.ok()).toBeTruthy()
  })

  test('unauthorized requests are rejected', async ({ request }) => {
    const r = await request.get(`${BACKEND}/chat-history/threads`)
    expect(r.status()).toBeGreaterThanOrEqual(401)
    expect(r.status()).toBeLessThan(500)
  })
})
