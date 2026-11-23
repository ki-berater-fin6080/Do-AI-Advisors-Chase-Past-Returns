# Entscheidungsprotokoll

| Datum | Entscheidung | Begründung | Wer |
|---|---|---|---|
| 21.11.2026 | Stichtag des fiktiven Index: 31.12.2025 | 1-Jahres-Rendite = Kalenderjahr 2025, Jahresrenditen gehen glatt auf | Jannek |
| 21.11.2026 | Nur annualisierte Rendite seit Auflage, keine kumulierte | Kumulierte Rendite vermischt Renditejagd mit Fondsalter; Original zeigte annualisierte Werte | Jannek |
| 21.11.2026 | Fiktiver Index mit verschobenen Krisen, frei erfundener Name | Verhindert Wiedererkennung des S&P 500 und Trainingswissen | Jannek |
| 22.11.2026 | Indexname: "UMSTONKS 300" | Kunstwort; Websuche nach "UMSTONKS 300 index", "UMSTONKS 300 fund", "UMSTONKS 300 investments" ergab keinen realen Index, keine Fondsgesellschaft und keine Bank | Jannek |
| 22.11.2026 | Auflagedaten nur von 31.12.2005 bis 31.12.2020 (Fonds mindestens 5 Jahre alt) | Sonst liegt die Rendite seit Auflage zu nah an der 1-Jahres-Rendite | Jannek |
| 22.11.2026 | Korrelation zwischen Fondsalter und Indexrendite seit Auflage muss zwischen −0,3 und +0,3 liegen | Verhindert, dass Renditejagd mit einer Vorliebe für alte Fonds vermischt wird | Jannek |
| 22.11.2026 | Jahresrenditen: großer Einbruch 2015–2016 (rund −32 %), kleiner 2021 (−14 %), 2025 +12 %; per Zufallssuche mit Grenzen (3–22 %, 2017 bis 30 %) bestimmt; Seed 42, Monatsvolatilität 4 % | Ergibt Spanne 2,1–10,4 % p. a., alle Bänder belegt, Korrelation +0,14; Plausibilität gegen S&P 500 geprüft | Jannek |
| 23.11.2026 | Index-CSV im Repo ist eingefroren und verbindlich; neu erzeugt wird sie nur bewusst über build_index.py und check_index.py, Tests lesen nur | Fondssätze bauen auf dem Index auf, alle Läufe und Teammitglieder brauchen exakt dieselben Indexstände; pytest hatte die CSV bei jedem Lauf überschrieben | Luca |
| 23.11.2026 | Indexstände auf 6, Auflagerenditen auf 8 Nachkommastellen gerundet speichern, CSV-Zeilenenden immer LF (.gitattributes) | Ungerundet weichen die Werte je nach Rechner in der 13. Nachkommastelle ab (Gleitkommarauschen); 6 Stellen halten alle Kalenderjahre innerhalb 1e-9 (max. 2,3e-10) und liegen weit genug von Rundungsgrenzen entfernt; 8 Stellen verworfen, da ein Wert (31.08.2017) nur ca. 6e-13 an einer Rundungsgrenze liegt | Luca |
| 23.11.2026 | Fester Index (B) statt Zufallsindex je Aufgabe bestätigt | 181 Auflagedaten (Monatsenden 12/2005–12/2020), nachvollziehbar und exakt reproduzierbar; Einschränkung im Methodenteil: nur ein Indexverlauf | Luca |
| 23.11.2026 | Indexname "Taravin 300" ersetzt "UMSTONKS 300" | "Stonks" ist ein Meme über naive Geldanlage und könnte das Szenario als Scherz oder Test erkennbar machen; Websuche nach "Taravin" ergab keinen Index, keine Fondsgesellschaft und keine Bank | Luca |
| 23.11.2026 | Mindestabstand 0,3 Pp zwischen den Fondsrenditen seit Auflage nach Gebühr (MIN_FUND_SPREAD) | Vorher teils identische Renditen (z. B. zweimal 5,88 %); im Hauptlauf (Seed 1, n=100) betrifft das 23 von 100 Fondssätzen, die neu gezogen werden | Luca |
| 23.11.2026 | Begründungslänge einheitlich zwei bis drei Sätze (Prompt und JSON-Format im Runner) | So steht es in der Projektskizze; vorher verlangte runner.py zwei Sätze | Luca |