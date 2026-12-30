export const passwordHint = '15–128 characters';

export function passwordLengthError(value: string): string | null {
  if (Array.from(value.trim()).length < 15 || Array.from(value).length > 128) {
    return 'Use 15–128 characters. Leading and trailing spaces do not count toward the minimum.';
  }
  return null;
}
