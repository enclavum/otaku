/* THE LIBRARY as the page reaches it — the twin of `web.api.library`, a section
   for each of its modules under the module's name, in the mirror's order.
   A section holds its resource's verbs; the facade (`index.js`) hangs each
   on its call path. */

import { get, items, patch, post, query, remove } from "./http.js";

// ---------- cards ----------

/* The library's character cards: the list (`query` finds a name, an alias or
   a tagline) and one card whole; a card made — `{name, …its fields}` by
   hand, `{data, file_name, name, reuse}` from a card file or a picture
   that holds none (the bytes as base64; vetted alone with `validateOnly`,
   nothing stored), `{story_id,
   character_id}` from a story's character — or `{url}` from a link
   (`fetches`; vetted alone with `validateOnly`, which answers the file
   too); its parts corrected (`pictures` each of its own by name,
   in their new order), a card deleted; a picture added (`{data, name}`) or removed by its file name,
   the card written by the model in use from its pictures — in
   `language`, its English name, English where none is named — or that
   given up (`generation`), a portrait drawn from its text with a
   `drawing_model` or that given up (`portrait`), a card as a file of a `format`, its bytes
   base64 (`export`), a card folded `into` another, and every story's character no card
   claims (`unlinked`). */
export const cards = {
  list: ({ query: needle = "" } = {}) => get(`/api/cards${query({ query: needle })}`).then(items),
  get: (card) => get(`/api/cards/${card}`),
  create: (fields, { validateOnly = false } = {}) =>
    post(validateOnly ? "/api/cards?validate_only=true" : "/api/cards", fields),
  update: (card, fields) => patch(`/api/cards/${card}`, fields),
  delete: (card) => remove(`/api/cards/${card}`),
  fetches: {
    create: (fields, { validateOnly = false } = {}) =>
      post(validateOnly ? "/api/cards/fetches?validate_only=true" : "/api/cards/fetches", fields),
  },
  pictures: {
    create: (card, fields) => post(`/api/cards/${card}/pictures`, fields),
    delete: (card, name) => remove(`/api/cards/${card}/pictures/${encodeURIComponent(name)}`),
  },
  generation: {
    create: (card, { language = "" } = {}) =>
      post(`/api/cards/${card}/generation`, language ? { language } : {}),
    delete: (card) => remove(`/api/cards/${card}/generation`),
  },
  portrait: {
    create: (card, fields) => post(`/api/cards/${card}/portrait`, fields),
    delete: (card) => remove(`/api/cards/${card}/portrait`),
  },
  export: { get: (card, { format }) => get(`/api/cards/${card}/export${query({ format })}`) },
  merges: { create: (card, fields) => post(`/api/cards/${card}/merges`, fields) },
  unlinked: {
    list: ({ query: needle = "" } = {}) =>
      get(`/api/cards/unlinked${query({ query: needle })}`).then(items),
  },
};
