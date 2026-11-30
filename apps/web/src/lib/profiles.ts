export type PublicDeck = {
  id: number;
  title: string;
  description: string;
  subject: string;
  card_count: number;
};

export type UserProfile = {
  username: string;
  display_name: string;
  bio: string;
  avatar_url: string | null;
  public_decks: PublicDeck[];
};

export async function apiError(response: Response, fallback: string): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === 'object' && 'detail' in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === 'string') return detail;
      if (Array.isArray(detail)) return detail.map(item =>
        item && typeof item === 'object' && 'msg' in item ? String(item.msg) : 'Invalid profile information.'
      ).join(' ');
    }
  } catch { /* fall back to the default message */ }
  return fallback;
}
