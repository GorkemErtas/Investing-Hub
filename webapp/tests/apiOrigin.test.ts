import { describe, expect, it } from 'vitest';
import { parseWebApiOrigin } from '../src/lib/apiOriginConfig';

describe('static frontend API origin', () => {
  it('keeps same-origin defaults and permits exact HTTPS API origins', () => {
    expect(parseWebApiOrigin(undefined, true)).toBe('');
    expect(parseWebApiOrigin('https://test.execute-api.eu-north-1.amazonaws.com', true)).toBe(
      'https://test.execute-api.eu-north-1.amazonaws.com',
    );
  });
  it.each([
    'http://api.example',
    'https://user:pass@api.example',
    'https://api.example/api',
    'https://api.example/',
    'https://api.example?token=x',
    'javascript:alert(1)',
  ])('rejects unsafe production origin %s', (value) => {
    expect(() => parseWebApiOrigin(value, true)).toThrow();
  });
});
