# Näringsliv – kvinnor i företagsledningen

Interaktiv statistik för Luleå, Sveriges kommuner, län och riket. Webbplatsen visar kvinnor bland registrerade företagsföreträdare enligt Bolagsverkets aggregerade registerstatistik.

**Webbplats:** https://lulea-statistik.github.io/naringsliv/

## Innehåll

- Luleå är förvalt. Alla 290 kommuner, 21 län och riket kan väljas.
- Jämförelse med riket eller en annan region, årsval och tidsserier.
- Fyra separata roller: vd, styrelseordförande och styrelseledamot i aktiebolag samt innehavare av enskild näringsverksamhet.
- Andel kvinnor bland företrädare med känt kön, antal kvinnor och män samt poster utan känt kön.
- Sökbar kommunjämförelse, högst tio tabellrader åt gången och CSV-export av hela det valda tabellurvalet.
- Statisk webbplats utan externa JavaScript-bibliotek, typsnitt, analysverktyg eller beroenden på Bolagsverkets server när användaren öppnar sidan.

## Källa och licens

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
