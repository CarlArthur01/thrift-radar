# Thrift Radar

Bevakar **Vinted**, **Sellpy** och **Tradera** efter begagnade plagg som liknar dina referensbilder,
och skickar en push-notis med direktlänk så fort något nytt dyker upp.

- Körs gratis på GitHub Actions var 15:e minut (publikt repo = obegränsade minuter).
- Bildlikhet räknas lokalt med en gratis modemodell (Marqo FashionSigLIP, med CLIP som reserv). Ingen AI-tjänst, inga tokens.
- Webbsida (GitHub Pages) där du ser alla träffar och lägger upp nya bevakningar.
- Notiser via [ntfy](https://ntfy.sh) (gratis app för iOS/Android).

## Så funkar det

1. En **bevakning** är en mapp i `docs/refs/<id>/` med en eller flera bilder och en `ref.json`
   (sökord, prisspann, storlek, färg, märken, ord att utesluta, kommentar).
2. Varje körning söker på sajterna med dina sökord (nyast först), filtrerar på pris/storlek,
   laddar ner miniatyrbilderna för nya annonser och jämför dem med dina referensbilder.
3. Annonser över likhetsgränsen sparas i `docs/matches.json` och skickas som notis.
   Märken du angett, matchande färg och kvalitetsmaterial (ull, kashmir, läder, mocka, linne, siden …) ger lite högre poäng.
4. Första gången en bevakning körs skickas bara en sammanfattning, sen en notis per ny träff (max 8 per körning).

## Inställningar (Settings → Secrets and variables → Actions)

| Hemlighet | Vad |
|---|---|
| `NTFY_TOPIC` | Din hemliga ntfy-kanal. Prenumerera på samma namn i ntfy-appen. |
| `TRADERA_APP_ID`, `TRADERA_APP_KEY` | Från ditt gratis utvecklarkonto på api.tradera.com. Utan dem hoppas Tradera över. |

## ref.json

```json
{
  "name": "Brun mockajacka",
  "keywords": ["mockajacka", "suede jacket"],
  "min_price": null,
  "max_price": 600,
  "sizes": ["M", "L"],
  "colors": ["brun", "cognac"],
  "brands": ["Our Legacy", "Acne"],
  "exclude": ["barn", "fuskmocka"],
  "comment": "Gärna vintage, rak passform",
  "sources": ["vinted", "sellpy", "tradera"],
  "threshold": null,
  "active": true
}
```

`threshold` = hur lik annonsen måste vara (0.70–0.90). `null` = automatiskt.

## Felsökning

- **Testsök:** Actions → "Sök efter plagg" → Run workflow → skriv ett sökord i "Testsök".
  Loggen visar hur många annonser varje sajt gav.
- **Vinted** blockerar ibland molnservrar. Status syns uppe till höger på webbsidan.
- Köra lokalt: `pip install torch --index-url https://download.pytorch.org/whl/cpu && pip install -r requirements.txt && python -m fyndvakt.run --no-notify`
