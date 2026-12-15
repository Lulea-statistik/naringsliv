# Källgranskning – kulturella och kreativa branscher

Granskad **15 december 2026**. Klassificeringen finns i `data/culture_classification.json`.

## Underlag och överföring

- [Kreativ Sektor: Malmö 2024](https://kreativsektor.se/wp-content/uploads/2025/12/KKB-Malmo-stad-Kreativ-Sektor-20251210.pdf), särskilt sidorna 7–10, 14 och 18.
- [Tabellbilagan till Malmörapporten](https://kreativsektor.se/wp-content/uploads/2025/12/tabeller-till-KKB-Malmo-20251210.xlsx), bladet **SNI-koder**.
- [Nationella metodrapporten 2025](https://kreativsektor.se/wp-content/uploads/2025/03/Rapport-Uppdaterad-statistik-for-de-kulturella-och-kreativa-branscherna-250331.pdf), särskilt sidorna 12–15, 34–35 och 41–43.

Kod, kodtext och källrad är mekaniskt överförda från Excelbilagan. Branschernas svenska visningsnamn har normaliserats. Beskrivningar och metodnoter är Luleå-statistiks sammanfattningar.

Bilagan innehåller **94 unika SNI 2007-koder**. Grundurvalet omfattar **93 koder och 16 delbranscher**. Den återstående koden, **46650 – Partihandel med kontorsmöbler**, är Malmös tillägg för sju särskilt granskade bolag. Den ligger i `additionalReviewCodes` med `excludedByDefault: true` och ingår inte i grundurvalet. Rapporttextens `44.650` är en felskrivning; bilagan anger `46.650`.

## Metod och användning för Luleå

Malmös företagssammanställning använder årsredovisningar, lokalkännedom och manuellt granskade branschunderlag. Den nationella metoden använder även kommersiella företagsdatabaser och SCB-uttag. Sekundära SNI-koder, tillägg och borttagningar av företag samt koncernavgränsning påverkar resultatet. Ett rent SNI-urval återskapar därför inte den fullständiga metoden.

Särskild granskning behövs för översättning/tolkning (`74300`), musik/filmhandel (`47630`) och spelutvecklare utanför `58210`. En verksamhet ska inte räknas flera gånger i sektortotalen. SNI 2025-data kräver en kontrollerad kodnyckel.

Malmös aktiebolag avgränsas främst genom besöksadress med granskning av sätesavvikelser; enskilda firmor genom sätesadress. Detta är inte automatiskt samma geografi eller enhet som SCB:s arbetsställen. Offentligt ägda bolags omsättning och anställda redovisas separat från huvudnyckeltalen. Föreningar och stiftelser ingår delvis, men offentlig och ideell kultur är inte heltäckande. Antal och ekonomiska värden för Malmö överförs inte till Luleå.

## Avvikelser i Malmöbilagan

| Kontroll | Iakttagelse | Hantering |
| --- | --- | --- |
| Övriga juridiska formers omsättning | `Nyckeltal!B16` anger 30 407 mkr, mer än totalen 28 433 mkr. Samma tal förekommer i den nationella rapporten. | Ingen rättning genom antagande; används inte som kommunjämförelse. |
| Sysselsatta inom litteratur | `Antal sysselsatta!B10` anger 392, medan `Enskilda näringsidkare!B10` anger 733 aktiva firmor. Det strider mot bilagans definition av sysselsatta. | Inga AB-anställda räknas fram genom subtraktion. |
| AB-omsättning | Sammanfattningen anger 26 917 mkr; branschsumman anger 26 918 mkr. | Möjlig avrundning, men orsaken är inte bekräftad. |

Malmös exakta värden publiceras inte i kultursidans gränssnitt som jämförelseunderlag.

## Genomförda kontroller

- 93 unika baskoder; varje kod hör till exakt en av 16 branscher.
- Samtliga 94 koder och kodtexter stämmer med sina källrader, inklusive det separata tillägget.
- Summan av branschernas kodlistor stämmer exakt med grundurvalet.
- Originalbilagans SHA256: `f8da73a45199c9578243a9fa9faaf10d7312a58d7f3bab362c42f798c2600b9d`.

Vid uppdatering ska källversion, kodsystem och eventuella ändringar av urvalet granskas före byte av klassificeringsfil.
