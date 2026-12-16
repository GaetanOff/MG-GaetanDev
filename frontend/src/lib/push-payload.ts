export interface PushPayload {
  title: string
  body: string
  url: string
  tag: string
}

/**
 * Lit le contenu d'une notification. Un contenu illisible donne tout de même un message : iOS
 * retire l'autorisation aux applications qui reçoivent une notification sans rien afficher.
 */
export function readPushPayload(text: string | undefined): PushPayload {
  const fallback = {
    title: 'MG Companion',
    body: "Ouvrez l'application pour voir la dernière alerte.",
    url: '/',
    tag: 'alerte',
  }
  try {
    const payload: unknown = JSON.parse(text ?? '')
    if (typeof payload !== 'object' || payload === null) return fallback
    const known = Object.entries(payload).filter(
      ([key, value]) => key in fallback && typeof value === 'string' && value !== '',
    )
    return { ...fallback, ...('title' in payload ? Object.fromEntries(known) : {}) }
  } catch {
    return fallback
  }
}
