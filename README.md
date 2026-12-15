# Näringsliv – statistik för Luleå och Norrbotten

Interaktiv näringslivsstatistik med tre sidor och tydliga källavgränsningar. Företrädarstatistiken och kulturinventeringen har Luleå som förval. Företagens överlevnad redovisas på länsnivå med Norrbotten som förval, eftersom källan inte har kommunuppgifter.

**Webbplats:** https://lulea-statistik.github.io/naringsliv/

## Sidor

| Sida | Innehåll | Källa |
| --- | --- | --- |
| [Kvinnor i företagsledningen](https://lulea-statistik.github.io/naringsliv/) | Registrerade företrädarroller, kommuner/län/riket, 2003–2026 | Bolagsverket |
| [Företagens överlevnad](https://lulea-statistik.github.io/naringsliv/overlevnad.html) | Treårsgrad 2024 och antal överlevare 2022–2024, tio branschgrupper och samtliga län/riket | Eurostat |
| [Kultur och kreativa branscher](https://lulea-statistik.github.io/naringsliv/kultur.html) | 16 delbranscher enligt Malmörapportens inventeringsram, öppna SCB-värden på detaljerad SNI-nivå och synlig datatäckning | Kreativ Sektor och SCB |

## Kvinnor i företagsledningen

- Luleå är förvalt. Alla 290 kommuner, 21 län och riket kan väljas.
- Jämförelse med riket eller en annan region, årsval och tidsserier.
- Fyra separata roller: vd, styrelseordförande och styrelseledamot i aktiebolag samt innehavare av enskild näringsverksamhet.
- Andel kvinnor bland företrädare med känt kön, antal kvinnor och män samt poster utan känt kön.
- Sökbar kommunjämförelse, högst tio tabellrader åt gången och CSV-export av hela det valda tabellurvalet.
- Statisk webbplats utan externa JavaScript-bibliotek, typsnitt, analysverktyg eller beroenden på Bolagsverkets server när användaren öppnar sidan.

## Källa och licens – företrädarstatistik

Källa: **Bolagsverket, statistik över företagsföreträdare**.

- [Källfil: foretradare_historik.csv](https://www.bolagsverket.se/statistik/foretradare_historik.csv)
- [Officiell variabelbeskrivning](https://bolagsverket.se/download/18.46f4138717c599ee403aac07/1638951733337/beskrivning-av-foretradare-csv-fil.xlsx)
- [Nedladdningsbara filer och villkor](https://bolagsverket.se/apierochoppnadata/hamtaforetagsinformation/nedladdningsbarafiler.2517.html)
- [Licens CC BY 2.5 SE](https://creativecommons.org/licenses/by/2.5/se/)

Bearbetning och presentation: Luleå statistik. Antalen har summerats efter år, sätesgeografi, företagsform och roll. Andelar och jämförelser är egna beräkningar. Publiceringen innebär inte att Bolagsverket har granskat eller godkänt bearbetningen.

Källsidan anger uppdatering första vardagen varje månad. Denna webbplats använder ett versionshanterat datapaket; sidan anropar inte Bolagsverket direkt. Dataår, källfilens senast ändrad-datum, hämtningstid och SHA256 lagras i `data/foretradare.json`. Råfilen är en tillfällig indatafil och ingår inte i Git-repot.

## Mått och avgränsningar

| Mått | Företagsform i källan | Rollkolumner |
| --- | --- | --- |
| Vd i aktiebolag | AB | Antal_VD + Antal_EVD |
| Styrelseordförande i aktiebolag | AB | Antal_OF |
| Innehavare av enskild näringsverksamhet | E | Antal_IN |
| Styrelseledamot i aktiebolag | AB | Antal_LE |

Extern vd, EVD, är enligt variabelbeskrivningen en vd som inte samtidigt är styrelsemedlem. Därför ingår både VD och EVD i vd-måttet.

Andel kvinnor beräknas som `100 × kvinnor / (kvinnor + män)`. Poster med könskategori `Okänt` eller `Org` ingår inte i den nämnaren utan redovisas separat. Källans könskategorier bevaras i valideringsunderlaget. När nämnaren är noll visas ingen andel. Saknad observation visas inte som noll. Län och riket beräknas från summerade antal, inte som medelvärden av kommunernas andelar.

Antalen avser registrerade uppdrag/företrädarposter inom respektive roll. Filen saknar person- och företagsidentiteter. Samma person kan förekomma i flera företag och roller. Vd, ordförande och övriga roller kan därför **inte** summeras till ett antal unika personer eller unika företag med kvinnlig ledning. Filen innehåller inte heller SNI/bransch eller filter för ekonomisk aktivitet och antal anställda.

Geografin avser företagets **säte**, inte arbetsställenas placering. Poster utan angiven kommun ingår i länet och riket där län är känt. De räknas inte som en extra kommun. Hebys länstillhörighet ändras under källans historik; kommunserien behålls och länsvärden beräknas enligt varje års källuppgifter.

AB omfattar företagsformen AB, både privata och publika aktiebolag. Det är ingen uppdelning efter privat/offentligt ägande. Bankaktiebolag, försäkringsaktiebolag och andra särskilda företagsformer med egna koder ingår inte i AB-filtret. E omfattar enskilda näringsidkare registrerade i Bolagsverkets material.

Årskolumnen har inget dokumenterat exakt referensdatum. Senaste årets registerläge ska inte tolkas som ett helt kalenderårs flöde eller automatiskt som ett värde per den 31 december. Ändringar mellan år kan också bero på registeruppdateringar.

## Uppdatera data

Databyggaren använder endast Pythons standardbibliotek. Kör från repots rot med Python 3.12 eller senare:

```bash
python scripts/build_data.py
python -m unittest discover -s tests -v
python scripts/build_data.py --validate-only
```

Det första kommandot hämtar och validerar källfilen och skriver de bearbetade filerna i `data/`. Ett misslyckat eller felaktigt källsvar ska inte ersätta ett fungerande datapaket. `--validate-only` läser befintligt datapaket och valideringsrapport utan nätverk eller skrivning.

För att bearbeta en redan hämtad källfil:

```bash
python scripts/build_data.py --input /sokvag/foretradare_historik.csv --last-modified 'Tue, 01 Dec 2026 11:16:01 GMT'
```

Datumet ovan är källans uppgift för den första importen. Vid senare importer ska källfilens verkliga `Last-Modified` användas, eller flaggan utelämnas om datumet inte är känt.

Granska förändringarna i `data/foretradare.json` och `data/validation.json` och för in dem i en pull request. Efter merge till `main` publiceras det nya datapaketet av den befintliga GitHub Pages-publiceringen. Ingen automatisk schemalagd datahämtning är aktiverad i denna första version.

## Kontroll och lokal förhandsvisning

`data/validation.json` innehåller källkontroller, kontrollsummor, totalsummor och restposter för saknad kommun. GitHub Actions kontrollerar datahantering, det lagrade datapaketet och JavaScript vid en pull request eller ändring av `main`.

Förhandsvisa lokalt:

```bash
python -m http.server 8000
```

Öppna `http://localhost:8000/`. Sidan ska öppnas via en webbserver, eftersom datapaketet läses med `fetch`.

GitHub Pages publicerar från repots rot i `main`. `.nojekyll` gör att den statiska webbplatsen kan publiceras utan Jekyll-bearbetning.


## Företagens överlevnad

Den separata sidan `overlevnad.html` använder Eurostats **publicerade överlevnadsgrad efter tre år** från dataset `bd_hgnace_r`. Graden är inte beräknad från Bolagsverkets nyregistreringar eller avregistreringar.

| Egenskap | Innehåll |
| --- | --- |
| Områden | 21 svenska län (NUTS 3) och riket; Norrbotten förvalt |
| Branscher | Tio NACE Rev. 2-grupper samt en separat total för källans samlade branschavgränsning |
| Överlevnadsgrad | Uppföljningsår 2024, startår 2021 |
| Antalsserie | Uppföljningsår 2022–2024, startår 2019–2021 |
| Startår | Uppföljningsår minus tre, alltså 2019–2021 |
| Grad | `ENT_SRVLR_BRTH_Y3_PC`, procent av startkohorten som överlevt tre år |
| Antal | `ENT_SRVL_Y3_NR`, antal överlevande i samma startkohort |

**2024 avser företag som startade 2021 och följts till 2024.** Procentuppgifterna för 2022 och 2023 saknas i källan. Det separata antalsdiagrammet visar därför antal treårsöverlevare för 2022–2024. Det jämför olika startkohorter, inte samma grupp vid olika åldrar; ett högre antal kan även bero på en större startkohort. Län och bransch är indelningen vid starten. Uppgifterna beskriver aktivitet, inte enbart att en registrering finns kvar. Aktivitet omfattar omsättning, sysselsättning eller investeringar. Tre kalenderår ska inte läsas som exakt 36 månader från varje företags startdatum.

Källans total omfattar NACE B–S exklusive O och S94. Jordbruk, skogsbruk och fiske ingår inte. Totalgraden används direkt från källan och är inte medelvärdet av branschernas eller länens procenttal. Saknade värden behålls som saknade och källans statusmarkeringar följer med till sidan och CSV-exporten. Ursprungskohortens antal återskapas inte ur avrundade procentsatser.

### Metodövergång och jämförbarhet

Svensk företagsdemografi bytte statistisk enhet 2022. Sveriges metadata hos Eurostat anger ett undantag: överlevnadsdata för företag födda 2017–2021 fortsätter att följa juridiska enheter för att behålla kohorternas jämförbarhet. Det omfattar startkohorterna på denna sida i första importen. Äldre och nya enheter eller separata registreringsserier blandas därför inte till en egen nämnare. En framtida import av kohorter födda 2022 eller senare behöver en förnyad metodkontroll.

Källa: Eurostat, hämtad 15 december 2026. Svensk presentation och bearbetning: Luleå-statistik. Eurostat ansvarar inte för bearbetningen. Data återanvänds enligt [Eurostats återanvändningsvillkor](https://ec.europa.eu/eurostat/help/copyright-notice).

Källor:

- [Eurostat: bd_hgnace_r](https://ec.europa.eu/eurostat/databrowser/view/bd_hgnace_r/default/table?lang=en)
- [Eurostats gemensamma metadata](https://ec.europa.eu/eurostat/cache/metadata/en/bd_sims.htm)
- [Sveriges metadata hos Eurostat](https://ec.europa.eu/eurostat/cache/metadata/EN/bd_simsbd21_se.htm)
- [Eurostats förklaring av startårets geografi och bransch](https://ec.europa.eu/eurostat/statistics-explained/index.php?title=Business_demography_statistics)
- [Tillväxtanalys: Företagens demografi 2024](https://www.tillvaxtanalys.se/statistik/foretagensdemografi/foretagensdemografi/foretagensdemografi2024.129295.html)

### Varför används inte den föreslagna Bolagsverksfilen?

Den granskade filen [ftgstat_oppna.csv](https://www.bolagsverket.se/statistik/ftgstat_oppna.csv) innehåller månadsvisa nyregistreringar, registrerade bestånd och avslutade registreringar efter företagsform och sätesgeografi. Den saknar bransch/SNI och identifierade startkohorter som följs över tid. AB, E och HB är företagsformer, inte branscher. Kvoten avslutade/nyregistrerade är därför inte ett överlevnadsmått.

Granskningen omfattade 407 295 rader och 37 kolumner, januari 1984–november 2026. Källfilen var ändrad 1 december 2026. [Bolagsverkets officiella variabelbeskrivning](https://bolagsverket.se/download/18.46f4138717c599ee403aac05/1638951733112/beskrivning-av-csv-fil.xlsx) definierar händelsekoderna 1=nyregistrerade, 2=alla registrerade och 3=avslutade. Bolagsverksfilen används inte som underlag för några siffror på överlevnadssidan.

### Uppdatera överlevnadsstatistiken

```bash
python scripts/build_survival_data.py
python -m unittest discover -s tests -v
python scripts/build_survival_data.py --validate-only
```

Importen lagrar `data/survival.json` och `data/survival_validation.json`. Valideringen kontrollerar bland annat rätt indikator, dimensionernas ordning, noll kontra saknat värde och källans statusflaggor. Alla hämtningar och kontroller görs före ersättning av befintligt underlag. `--validate-only` använder sparade filer utan nätverk. Källans uppdateringsdatum och tidpunkten för importen redovisas separat. Ingen schemalagd datahämtning är aktiverad.

## Kultur och kreativa branscher

`kultur.html` använder Malmörapportens **16 delbranscher som inventeringsram** och visar publicerade företagsantal och medianrörelsemarginaler från SCB:s branschnyckeltal. Luleå är förvalt. Malmöjämförelsen använder samma SCB-underlag, inte Malmörapportens totalsiffror.

Sidan skiljer mellan en bred definition av sektorn och de uppgifter som kan visas med öppna data. Den utgör **inte en fullständig företagsinventering enligt Malmömetoden**. Många kulturaktörer saknas i den öppna källans population och många små SNI-grupper saknar publicerade värden.

### Avgränsning och datatäckning

- SCB-underlaget omfattar huvudsakligen aktiebolag och ekonomiska föreningar med minst 10 000 kronor i omsättning, med ytterligare avgränsningar, bortfall och publiceringsregler. Antalen avser juridiska enheter i nyckeltalsunderlaget, inte ett komplett företagsregister eller lokala arbetsställen. Regionen följer SCB:s indelning i BNT04; dess anknytning till säte eller besöksadress är inte verifierad i den granskade dokumentationen.
- Antal och medianrörelsemarginal visas per exakt SNI-kod. Medianerna summeras eller medelvärdesbildas inte till en delbransch eller en sektortotal.
- Saknade eller opublicerade värden visas som saknade. De är inte noll. SNI-kod 23490 saknas helt i den regionala tabellens valmängd och ersätts inte med en bredare näringsgren.
- Datatäckningen avser hur många av inventeringens koder som har ett publicerat antalsvärde. Den anger inte hur stor andel av kultursektorns företag som täcks.
- Ofullständiga delsummor används inte som kultursektorns storlek, marknadsandel eller tillväxt. Tidsdiagrammet gäller en vald, exakt SNI-kod och lämnar luckor där data saknas.
- Serien 2015–2024 och rapportens kodnyckel avser **SNI 2007**. SCB:s nyare årgångar med SNI 2025 kopplas inte ihop med kodlistan utan en särskild granskning av kodövergången.

### Den breda inventeringsramen

De 16 delbranscherna är arkitektur; arkiv, kulturarv och museer; dataspel; design; film och tv; foto; konst; konsthantverk; litteratur; litterärt och konstnärligt skapande; mode; musik; möbler; press och radio; reklam och kommunikation; samt scenkonst.

`data/culture_classification.json` återger **93 unika baskoder** med delbransch och källrad från originalbilagan. Bilagan har även en 94:e kod, 46650 (partihandel med kontorsmöbler), som Malmö använder för sju manuellt granskade företag. Den ligger separat som granskningskod och ingår inte automatiskt i Luleås underlag. Koder för exempelvis dataspel, översättning och tolkning behöver ytterligare företagsgranskning för att motsvara Malmömetoden.

Malmörapporten bygger på företagsuppgifter, årsredovisningar, kompletterande registeruttag och manuell klassificering. Den omfattar fler juridiska former än SCB:s branschnyckeltal och använder delvis uppskattningar. Offentligt ägda bolags anställda och omsättning redovisas separat från rapportens huvudnyckeltal. Ingen nationell schablon eller Malmöandel används för att uppskatta Luleåvärden.

För en fullständig lokal inventering behövs ett företagsunderlag med relevanta SNI-koder, geografisk anknytning, företagsform och ekonomiska uppgifter samt granskning av bland annat sekundära SNI-koder, spelföretag, ideella aktörer och offentlig kultur. Budgetar, besök och deltagare ska hållas åtskilda från företagens omsättning och anställda.

### Källor och granskning

- [Kreativ Sektor: rapporter och statistik](https://kreativsektor.se/rapporter-och-statistik/)
- [Malmörapporten, december 2025](https://kreativsektor.se/wp-content/uploads/2025/12/KKB-Malmo-stad-Kreativ-Sektor-20251210.pdf)
- [Malmös tabellbilaga och SNI-koder](https://kreativsektor.se/wp-content/uploads/2025/12/tabeller-till-KKB-Malmo-20251210.xlsx)
- [SCB: branschnyckeltal och dokumentation](https://www.scb.se/vara-tjanster/oppna-data/branschnyckeltal/)
- [SCB: regionala branschnyckeltal, SNI 2007](https://www.statistikdatabasen.scb.se/pxweb/sv/ssd/START__NV__NV0109__NV0109O/BNT04/)

Bearbetning och presentation: Luleå-statistik. Klassifikationsfilen anger originalbilagans kontrollsumma. [Källgranskningen](docs/culture-source-review.md) dokumenterar skillnader mellan rapporttext och bilaga samt numeriska motsägelser som gör att Malmörapportens belopp inte används som jämförelsevärden på sidan.

### Uppdatera kulturunderlaget

```bash
python scripts/build_culture_data.py --refresh
python -m unittest discover -s tests -v
python scripts/build_culture_data.py --validate-only
```

`--refresh` hämtar samma uttryckliga urval från SCB. Utan flaggan återskapas data från de versionshanterade källfilerna under `data/culture/`. `--validate-only` kontrollerar kontrollsummor och återskapar samtliga observationer utan nätverk eller skrivning.

`data/culture.json` innehåller publicerade värden, saknade observationer, datatäckning och källmetadata. `data/culture_validation.json` innehåller kontroller av urval, klassifikation och beräkningar. Den statiska sidan anropar inte SCB när besökaren öppnar den. En framtida utökning till SNI 2025 eller mikrodata kräver en separat metodkontroll; ingen schemalagd datahämtning är aktiverad.
