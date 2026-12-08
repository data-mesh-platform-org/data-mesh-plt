import { describe, it, expect } from 'vitest'
import { daysLeft, expiresIn, inRenewalWindow } from './accessDates'

const DAY = 24 * 60 * 60 * 1000
const NOW = Date.UTC(2026, 11, 8, 12)
const at = (days: number) => new Date(NOW + days * DAY).toISOString()

describe('access dates', () => {
  it('counts whole days left, rounded up', () => {
    expect(daysLeft(at(9), NOW)).toBe(9)
    expect(daysLeft(at(8.2), NOW)).toBe(9)
    expect(daysLeft(null, NOW)).toBeNull()
  })

  it('renews from 14 days before expiry until it expires', () => {
    expect(inRenewalWindow(at(15), NOW)).toBe(false)
    expect(inRenewalWindow(at(14), NOW)).toBe(true)
    expect(inRenewalWindow(at(0), NOW)).toBe(true)
    expect(inRenewalWindow(at(-1), NOW)).toBe(false)
    expect(inRenewalWindow(null, NOW)).toBe(false)
  })

  it('says when access expires', () => {
    expect(expiresIn(at(9), NOW)).toBe('Expires in 9 days')
    expect(expiresIn(at(1), NOW)).toBe('Expires in 1 day')
    expect(expiresIn(at(0), NOW)).toBe('Expires today')
    expect(expiresIn(null, NOW)).toBe('No expiry')
  })
})
