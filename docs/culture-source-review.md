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

## Lokalt SCB-uttag: 30 oktober 2026

Uppgiftslämnaren har bekräftat att varje rad är ett unikt företag och att uttaget avser verksamma företag i Luleå den 30 oktober 2026, med SCB som källa. Filens tre kolumner beskriver endast `Bransch 1`. Därför används formuleringen **första redovisade bransch**. Företagsidentitet, geografisk registerprincip, företagsform och aktivitetsdefinition saknas i filen och har inte kontrollerats oberoende.

Alla 10 550 datarader har kontrollerats. Det finns 531 kända SNI 2025-koder samt 27 företag med kod 00000/Okänd. Upprepade kodrader behålls eftersom de representerar olika företag enligt uppgiftslämnaren. Den lokala aggregeringen publicerar kodfrekvenser, inte den ursprungliga radlistan.

### Övergång mellan klassifikationerna

SCB:s [framåtgående nyckel](https://www.scb.se/contentassets/d43b798da37140999abf883e206d0545/nyckel-sni2007---sni2025.xlsx) och [omvända nyckel](https://www.scb.se/contentassets/d43b798da37140999abf883e206d0545/sni-_2025-sni_2007.xlsx) har granskats var för sig. Båda innehåller identiska 1 404 par mellan 821 SNI 2007-koder och 835 SNI 2025-koder. De innehåller inga fördelningsvikter eller delkodsflaggor. Koder och namn har dessutom jämförts med [SNI 2025-katalogen](https://www.scb.se/globalassets/sni-2025.xlsx).

Samtliga gamla ursprungskoder måste granskas, även de som ligger utanför kultururvalet. Ett oförändrat kodnummer garanterar inte oförändrad verksamhet: 77220 avser exempelvis en bredare uthyrningskod i SNI 2025 än den tidigare videouthyrningen.

De 93 baskoderna når 95 nya koder. Av dessa har 63 koder ursprung enbart inom en av de 16 delbranscherna, två har ursprung enbart inom kulturkodramen men korsar delbranscher och 30 har även ursprung utanför baskoderna. I det lokala uttaget motsvarar detta 790 entydigt branschfördelade företag, 13 ofördelade inom kodramen och 128 med avgränsningsbehov.

**803 är därför antalet företag inom den strikt översatta kodramen.** Det är inte en fullständig företagsinventering, ett skattat totalantal eller ett bevisat minimiantal enligt Malmömetodens företagsgranskning. Exempelvis kräver 74300 fortfarande granskning av översättning kontra tolkning, och spelutvecklare utanför de valda koderna kan saknas.

Att en kod kräver avgränsningsbeslut innebär inte att den är icke-kulturell. De nya klädhandelskoderna 47711 och 47712 omfattar sammanlagt 55 företag i uttaget, men har också ursprung från gamla generella handelsformer. Konsthandel och gallerier, 47692, omfattar sex företag med samma typ av avgränsningsfråga. De redovisas i granskningsgruppen på den separata metodsidan. Bildkonstnärligt skapande tillhör däremot rapportens grupp Litterärt och konstnärligt skapande, inte gruppen Konsthandel/galleriverksamhet.

De 13 ofördelade företagen finns i 18122 (12 företag; Foto/Litteratur) och 13300 (ett företag; Litteratur/Mode). De räknas en gång inom kodramen och fördelas inte med schabloner. Även 27 företag med okänd bransch ligger kvar i nämnaren 10 550.

En oberoende beräkning från originalfilen och båda Excelnycklarna har bekräftat samtliga kategorisummor och antal per delbransch. Den nya ögonblicksbilden kopplas inte till tidsserien för branschnyckeltal: olika populationer och klassifikationer får inte tolkas som företagens tillväxt.

### Statistikvisning och separat metodsida

Användaren har begärt att gränsfall och företag som behöver granskas flyttas till en metodsida, medan statistiksidan visar ett avgränsat urval. Därför använder 2026-delen på `kultur.html` endast entydigt branschfördelade kodrader, med ett uttryckligt undantag för **74300 – Översättning och tolkning**. Den ursprungliga kodklassningen i datapaketet behålls för spårbarhet.

74300 har en entydig kodövergång, men en konkret kvarvarande verksamhetsavgränsning: översättning och tolkning behöver granskas var för sig enligt den befintliga källnoten. Uttagets **11 företag** i den koden kan inte delas upp med tillgängliga uppgifter. De visas därför på `kultur-metod.html` och räknas inte i huvudstatistiken. Detta är ett försiktigt urval i avvaktan på granskning, inte ett påstående att alla elva företag är icke-kulturella.

| Avgränsning | Företag | Betydelse |
| --- | ---: | --- |
| Inom den historiska kodramen | 803 | Alla ursprungskoder finns i de 93 baskoderna. |
| Entydigt branschfördelade enligt kodnyckeln | 790 | De 13 företagen i branschöverskridande koder har lyfts ur. |
| Visade på statistiksidan | 779 | Ytterligare 11 företag i översättning/tolkning har undantagits. |

De **779 visade företagen** finns i **45 observerade kodgrupper** och fördelas på de 16 delbranscherna. Litteratur blir 15 företag, mot 26 i den ofiltrerade branschklassningen. Andelen är 779/10 550 = **7,38 procent**, visat som **7,4 procent**. Nämnaren omfattar fortsatt hela uttaget, även okänd bransch och undantagna fall. Det är ingen uppskattning av hela kultursektorns storlek eller andel.

På metodsidan redovisas **152 undantagna företag i 28 kodgrupper**, med sökning, förklaringar och export:

- 128 företag i 25 koder med både ursprung inom och utanför den historiska kodramen.
- 13 företag i två koder inom kodramen men över flera delbranscher.
- 11 företag i en kod för översättning/tolkning, där den faktiska verksamheten behöver avgränsas.

Samtliga grupper är disjunkta. Den fullständiga avstämningen är **779 visade + 152 undantagna + 9 592 övriga + 27 okända = 10 550 företag**. De 152 är inte alla företag utanför statistiken; de är de kulturanknutna kodgrupper som särredovisas för granskning eller placering. Hela kodfördelningen och den ursprungliga klassningen finns också på metodsidan.

Kontrollen av samtliga befintliga `companyReviewNotes` visar tre typer av noter på de branschfördelade raderna. Endast översättning/tolkning kräver den ovan beskrivna verksamhetsuppdelningen. Noten för 58210 (13 företag) handlar om spelutvecklare utanför kodurvalet och motiverar inte att dataspelsutgivarna utesluts. Noterna för 90110, 90120, 90130, 90200, 90310 och 90390 (sammanlagt 340 företag) gäller överlapp mellan kulturuttryck och dubbelräkning; uttaget räknar redan varje företag en gång efter redovisad bransch. Dessa koder behålls. Kvarvarande noter redovisas på metodsidan utan att beteckna varje företag som manuellt granskat.

Det historiska BNT-underlaget 2015–2024 påverkas inte av det nya visningsurvalet för 2026. Företagsantal eller avgränsningar mellan dessa underlag ska inte jämföras som tillväxt.
