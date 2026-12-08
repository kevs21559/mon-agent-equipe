// Binding D1 : DB. Secret : VIDEO_QUEUE_TOKEN (32 caractères aléatoires minimum).
const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }
});
async function autorise(request, token) {
  if (typeof token !== 'string' || token.length < 32) return false;
  const encode = new TextEncoder();
  const empreinte = async s => new Uint8Array(await crypto.subtle.digest('SHA-256', encode.encode(s)));
  const a = await empreinte(request.headers.get('Authorization') || '');
  const b = await empreinte('Bearer ' + token);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}
export default {
  async fetch(request, env) {
    if (!await autorise(request, env.VIDEO_QUEUE_TOKEN)) return json({ erreur: 'Non autorisé' }, 401);
    if (!env.DB) return json({ erreur: 'Liaison DB absente' }, 503);
    const path = new URL(request.url).pathname;
    try {
      if (request.method === 'GET' && path === '/health') return json({ ok: true });
      if (request.method === 'GET' && /^\/jobs\/[a-f0-9]{32}$/.test(path)) {
        const row = await env.DB.prepare('SELECT id, statut, resultat FROM jobs WHERE id=?').bind(path.split('/')[2]).first();
        return json(row || {}, row ? 200 : 404);
      }
      if (request.method !== 'POST' || !['/jobs', '/claim', '/complete'].includes(path)) return json({}, 404);
      // Lecture bornée même si le client omet Content-Length.
      if (Number(request.headers.get('Content-Length')) > 150000) return json({}, 413);
      const reader = request.body?.getReader();
      if (!reader) return json({}, 400);
      let size = 0;
      const chunks = [];
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > 150000) { await reader.cancel(); return json({}, 413); }
        chunks.push(value);
      }
      const bytes = new Uint8Array(size);
      let offset = 0;
      for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
      let data;
      try { data = JSON.parse(new TextDecoder().decode(bytes)); } catch { return json({}, 400); }
      if (!data || typeof data !== 'object' || Array.isArray(data)) return json({}, 400);
      if (path === '/jobs') {
        if (typeof data.demande !== 'string' || !data.demande.trim() || data.demande.length > 20000) return json({}, 400);
        const id = crypto.randomUUID().replaceAll('-', '');
        await env.DB.prepare('INSERT INTO jobs (id, demande, cree) VALUES (?, ?, ?)').bind(id, data.demande, Date.now()).run();
        return json({ id, statut: 'attente' });
      }
      if (path === '/claim') {
        const bail = crypto.randomUUID() + crypto.randomUUID();
        // Une seule instruction atomique : deux PC ne prennent pas la même tâche.
        const row = await env.DB.prepare("UPDATE jobs SET statut='en_cours', bail=? WHERE id=(SELECT id FROM jobs WHERE statut='attente' ORDER BY cree, id LIMIT 1) AND statut='attente' RETURNING id, demande, bail").bind(bail).first();
        return json(row || {});
      }
      if (!/^[a-f0-9]{32}$/.test(data.id || '') || typeof data.bail !== 'string' || !data.bail || typeof data.resultat !== 'string' || data.resultat.length > 100000) return json({}, 400);
      const statut = data.echec ? 'echec' : 'termine';
      const result = await env.DB.prepare("UPDATE jobs SET statut=?, resultat=? WHERE id=? AND bail=? AND statut='en_cours'").bind(statut, data.resultat, data.id, data.bail).run();
      if (result.meta.changes) return json({ ok: true });
      // Acquittement idempotent après perte de la réponse HTTP, sans refaire le montage.
      const precedent = await env.DB.prepare('SELECT statut, resultat, bail FROM jobs WHERE id=?').bind(data.id).first();
      if (precedent?.bail === data.bail && precedent.statut === statut && precedent.resultat === data.resultat) return json({ ok: true });
      return json({ erreur: 'Bail invalide' }, 409);
    } catch {
      return json({ erreur: 'Erreur de base de données ; vérifier le schéma D1' }, 500);
    }
  }
};
