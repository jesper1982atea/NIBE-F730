# Ändringslogg

## 0.2.70

- Översikten har ett nytt kort, *Värmens elkostnad*: vad värme och
  varmvatten kostade de senaste 7 hela dagarna jämfört med veckan före,
  hur stor del elpatronen stod för, vad tidpunkten gav jämfört med
  dygnets snittpris och förbrukningen i kWh. Samma data som
  Besparingskalkylen (30 dagar), som länkas för detaljer per dag. Kortet
  döljs när det saknas kostnadsdata.

## 0.2.69

Tre idéer lånade från [NibePilot](https://github.com/fpow1/nibepilot) (MIT).

- *Återgå till grundvärdet när styrningen stängs av* (av från början, under
  Säkerhet och finjustering). När styrningen stängs av eller tillägget
  stoppas skrivs grundvärdet (med baskorrigeringen) tillbaka till pumpen,
  så att en tillfällig sänkning vid dyr el inte blir kvar medan ingen styr.
  Gäller inte under semester eller pumptest, som återställer själva.
- Besparingskalkylen visar *En grad varmare inne · per månad*: pumpens kWh
  per dygn mot skillnaden inne–ute, så att varmvattnet räknas bort. Dagar
  med eldning och ofullständig mätning ingår inte. Är vädret för jämnt
  visas kvoten som en övre gräns.
- Väderframförhållningen kan *räkna med vind och sol* (av från början).
  Prognosen jämförs då som upplevd temperatur: halva vindkylan vid hård
  vind och upp till 2 °C för sol dagtid. Ökar vinden höjs kurvan i förväg,
  väntas sol sänks den. Följer regelns läge av, skugga eller på.

## 0.2.68

- Väderframförhållning (av från början, med skuggläge). Comfort jämför
  prognosen nu med prognosen 3 timmar fram och höjer kurvan i förväg när
  det väntas bli kallare, eller sänker den när det väntas bli varmare
  (0,25 steg per grad, högst 1,5 steg). Vid dyr el och medan kaminen
  brinner höjer den aldrig.
- Lägsta gräns vid dyr el (*Får bli kallare vid dyr el*, 0 = av). Inom
  gränsen behålls sänkningen vid dyr el och värmen höjs inte; under
  gränsen styr Comfort som vanligt tills rummen är 0,2 °C över den.
- Prognoskortet säger inte längre att prognosen aldrig styr värmen.
- Kaminen upptäcks även i öppen planlösning. Husmodellen lär sig hur fort
  huset normalt värms av pumpen (högst 0,2–1,0 °C/h); värms kaminrummen
  minst 0,5 °C fortare än så och leder övriga rum räknas det som extravärme,
  även när jämförelserummen också blir varmare.
- Husmodellen räknar inte in timmar med oförklarad extravärme (till exempel
  en missad brasa eller sol) och sex timmar efteråt.
- Baskorrigeringen lär inte av att det är mer än 1 °C för varmt (nästan
  alltid okänd värme) och står still medan en brasa misstänks och sex timmar
  efter att den tagit slut. För kallt räknas som tidigare.
- Elpatronen: när varmvattenskyddet har släppt begränsningen laddas
  varmvattnet klart (laddgivaren minst 6 °C över gränsen) innan elpatronen
  begränsas igen, i stället för att växla fram och tillbaka.
- Ingen förvärmning när huset redan är varmare än förvärmningsmålet.
- Förvärmning de billigaste timmarna (av från början, med skuggläge): med en
  bra husmodell får förvärmningen sluta upp till två timmar före dyrperioden
  när de timmarna är billigare.

## 0.2.67

- Kompressordiagnostiken analyserar även larm där automatisk kvittering
  spärrats, exempelvis när myUplink ger ett UUID. Om analysfönstret saknar
  data visas orsaken. Varmvattenladdning nära larmet visas som en observation,
  inte en fastställd orsak. Kvitteringsskydden är oförändrade.

## 0.2.66

- Rumskorten visar vilka givare som ingår i det styrande snittet och
  förklarar hur värmen från ett närliggande element kan påverka en
  termostatgivare. Upprepade förklaringar ersätter inte viktiga varningar.

## 0.2.65

- Varmvattenvyn visar observerade laddningar, hur länge de har pågått,
  temperaturer, varmvattenläge och larmstatus under och efter laddningen.
  Den visar även avlästa kurvförändringar och larmuppföljning. Saknade
  prover eller larmstatus visas som osäkert, inte som en felfri körning.
- En länk i varmvattenvyn leder direkt till inställningen där prisstyrning
  kan aktiveras eller pausas. Pumpens befintliga varmvattenläge behålls när
  prisstyrningen pausas; själva varmvattenproduktionen stängs inte av.

## 0.2.64

- Kompressordiagnostik loggar pumpvärden och möjliga korta körningar i sju
  dagar. Valfri automatisk kvittering av ett entydigt numeriskt larm 229 är
  avstängd som standard och kräver 30 minuters larmfri baslinje samt ett
  komplett analysfönster på 30 minuter före och 10 minuter efter larmet.
  Saknade sensorer eller datagap spärrar funktionen; högst en begäran görs
  utan automatiska återförsök. Diagnostikvyn visar analysens begränsningar
  och försiktiga förslag på kod- och systemkontroller.

## 0.2.63

- Radiatortermostater styrda av rumsgivare (av från början, med skuggläge).
  En smart radiatortermostat mäter vid elementet och visar ofta fel. Nu
  kan du para ihop den med en rumsgivare i samma rum: är rummet minst
  0,8 °C över målet i 15 minuter (t.ex. när kaminen brinner) sänks
  termostatens börvärde till 16 °C så att ventilen stryper, och det
  tidigare börvärdet skrivs tillbaka när rummet svalnat till målet
  +0,2 °C. Gränserna går att ändra. Börvärdet återställs också om
  rumsgivaren tystnar, automatiken eller funktionen stängs av, pumpen
  larmar 229 eller tillägget stoppas. Ändrar du börvärdet själv under
  strypningen lämnas det orört.

## 0.2.60

- Antalet installationer räknas nu riktigt. Tillägget skickar var 6:e
  timme bara ett slumpat id och versionsnumret till en liten räknare, och
  sidhuvudet visar hur många installationer som varit aktiva senaste
  veckan. Inget om hemmet, pumpen, temperaturer eller priser skickas och
  ingen IP-adress sparas. Påslaget från början; stäng av under
  Inställningar → Home Assistant, så tas id:t bort ur räkningen. Den
  gamla siffran byggde på GitHubs klonstatistik och räknade mest
  testkörningar och botar.

## 0.2.59

- Varmvattenvakt för elpatronbegränsningen (på från början): när
  laddgivaren BT6 är under 38 °C eller toppen BT7 under 45 °C släpps
  begränsningen direkt, och en ny begränsning kräver 2 °C marginal. Toppen
  ensam räcker inte: den kan visa 43 °C fast tanken nästan är tom. Kan
  givarna inte läsas begränsas elpatronen inte. Gränserna går att ändra.
- Med varmvattenvakten på går det att välja 0 kW som max eltillsats vid
  dyr el. Värmen i huset skyddas som förut av inne- och utegränserna.
- Varmvatten på billig el laddar även före dyra timmar: läget vid billig
  el väljs 120 minuter (inställbart, 0 = av) innan en dyr period börjar,
  så att tanken är full när elpatronen begränsas.
- Väljare, rumskort och ändringsloggen byggs inte längre om var 15:e
  sekund. "Följ rum" gick inte att öppna genom att klicka på själva
  väljaren (listan stängdes direkt), ett klick på ett rumskort kunde
  försvinna och öppnade "Tekniska detaljer" fälldes ihop. Inställningarna
  byggs inte om medan ett fält har fokus.

## 0.2.58

- Kaminkortet visar vad brasorna sparade på pumpens el de senaste 30
  dagarna: per brasa och totalt, i kWh och kronor, med en ungefärlig
  osäkerhet. Jämförelsen görs mot timmar utan brasa vid samma
  utetemperatur, under brasan och sex timmar efter.
- Korta avbrott i myUplink (högst 10 minuter) fylls med senast kända värde
  i stället för att ge luckor. Timvärden, elpatronens körningar och
  besparingsdagarna får därför data för nästan alla timmar.
- Elpatronens körningar: ett stadigt värde gäller till nästa rapport (högst
  2 timmar), körningar delas inte upp av avbrott, och "pågick vid periodens
  slut" eller "exakt stopp okänt" visas i klartext. Elpatronens kWh stämmer
  nu med pumpens totala uppskattning.
- Värden vid elpatronstart: driftläge från prioritetsgivaren när
  statusgivaren är en räknare (F370), senast rapporterat värde (högst ett
  dygn), och värden pumpen saknar (som gradminuter) visas inte.
- Pumpkortet och larmkortet visar inte värden som pumpen inte har.
- Energi: perioden med båda datumen, uppskattningen förklaras en gång,
  "data saknas" i stället för streck, "ingen ändring" i besparingstabellen,
  tom före/efter-kolumn döljs och tomma dagar före historiken visas inte.
- Inlärning: med gott om data men inget rimligt samband förklarar texten
  varför, i stället för att be om fler kurvändringar.
- Pauser loggas med orsak. Sol och batteri säger hur många timmar som inte
  kunde fördelas och varför.
- Svensk talformatering i värmeplanens skäl, rumslistan och
  kurvförskjutningens givare; inget "−0".

## 0.2.57

- Rumskorten i Hemma just nu får tillbaka sin diskreta glasstil i mörkt tema
  (de blev helgröna av knappstilen) och småtexten går att läsa igen.
- Navigeringen markerar bara den valda fliken.
- Ljust tema: stora värden i översiktens rutor och förklaringen under
  rumsgrafen syns igen.
- Rumsnamn utan upprepat "Temperatur", en decimal och ingen tom
  "Enhet"-rad för vanliga temperaturgivare.
- Antal installationer (unika senaste 14 dagarna) visas som en liten etikett
  högst upp, inte bara i sidfoten.
- Rumskorten i samma rad blir lika höga även när ett rum har en rad mindre text.

## 0.2.56

- Gör rumskorten tydligare med separat rumstemperatur, avvikelse och
  termostatbörvärde.
- Tar bort den stora orange varmrumsrutan och visar i stället en diskret
  markering på berörda rumskort.

## 0.2.55

- Hemma just nu visar klickbara rumskort med aktuell temperatur,
  avvikelse från målet och termostatens börvärde.
- Visa temperaturhistorik för ett valt rum och en separat utetemperaturgraf.
  Uppmätta värden och väderprognos skiljs åt visuellt.

## 0.2.54

- Måltemperatur, innetemperatur, uteväder och nästa värmejustering visas
  högst upp i alla vyer.
- Pumpöversikten visar de viktigaste driftvärdena först och samlar övriga
  eller saknade mätvärden bakom utfällbara avsnitt.
- Förtydligar uppdateringsfel vid HTTP 401 så det framgår om Home Assistant
  nekar tilläggets token eller webbpanelens inloggningssession.

## 0.2.53

- Pumpar utan elmätare (t.ex. F370) får en uppskattad elförbrukning i stället
  för ett felmeddelande: kompressorn räknas som 0,5 kW när den går (fast
  varvtal; uppmätt 0,47 kW i median på 20 starter mot husets elmätare),
  plus elpatronens rapporterade effekt och 50 W för fläkt och
  cirkulationspump. Besparingskalkyl, prisflytt och kostnad visas då med
  texten "Uppskattning – pumpen saknar elmätare". Okänd status ger lucka,
  aldrig noll.
- Uppskattningen kan kalibreras mot husets förbrukning (ny valfri inställning,
  W/kW-givare, t.ex. växelriktarens husförbrukning): kompressorns effekt mäts
  som husets ökning vid kompressorstarter de senaste 14 dagarna när elpatronen
  är av (median, orimliga steg utelämnas, minst 5 starter). Annars 0,5 kW.
- Fel från API:t, till exempel att elmätare saknas för besparingskalkylen, svarar
  med HTTP 422 i stället för 502. En Cloudflare-tunnel framför Home Assistant
  ersatte 502-svaren med en egen felsida, så sidan visade "ingress gav en
  webbsida" i stället för den verkliga orsaken.
- "För kallt inne" släpper en begränsning som gäller först när rummen är
  0,2 °C under gränsen. Ett enda givarsteg precis vid gränsen gav annars en
  återställning via molnet inom några minuter. En ny begränsning kräver
  fortfarande att rummen ligger på gränsen.
- Händelsen för återställning anger den verkliga orsaken, till exempel
  "för kallt inne" eller "efter omstart", i stället för "styrningen behöver
  återställning".

## 0.2.52

- Besparingskalkylen visar kostnad och kWh före/efter varje bekräftad
  kurv- eller termostatändring, tillsammans med de styrbidrag som ledde till
  ändringen. Inställningsändringar visas separat med tidpunkt och värden.
- Tar bort en missvisande sammanlagd styrändringssumma. Dag- och månadsvärden
  markeras som observerade jämförelser, inte som bevisad eller garanterad
  besparing; inställningsloggarna visar inte i sig deras ekonomiska effekt.

## 0.2.51

- Grupperad navigering: översikt, värme, varmvatten, energi, pump och larm
  samt inställningar visas som egna områden i stället för en lång sida.
- Den klassiska helsidan finns kvar och kan återställas med ett klick. Valet
  sparas i webbläsaren, och grupperad vy kommer ihåg senast valda område.

## 0.2.50

- Ny besparingskalkyl med pumpens faktiska kostnad per dag och månad för
  7, 30 eller 90 hela kalenderdagar. Saknade mät- eller prisperioder redovisas
  som dataluckor och räknas inte som noll.
- Visar prisets tidsfördelning separat från förbrukningen och uppskattade
  kostnadsskillnader runt bekräftade kurv- och termostatändringar. Dessa
  uppskattningar är inte bevis på orsak eller garanterad besparing.
- Visar elpatronens kostnad och observerade körperioder; kostnaden ingår redan
  i pumpens totala kostnad.

## 0.2.49

- Elpatronbegränsningen håller vid korta myUplink-avbrott: en begränsning som
  redan gäller behålls i högst 10 minuter när pumpens värden saknas, i stället
  för att full effekt återställs direkt efter varje skrivning.
- Elpatronbegränsningen hålls genom korta prisdippar: minst 45 minuter, och
  släpps först när priset är tydligt lägre. Billigt pris, förvärmning och
  komfortspärrarna släpper den fortfarande direkt.
- Varmvattenläge föreslås även för F370 och liknande som bara har
  `comfort_mode` (Economy/Normal/Lux). `*_hot_water_comfort_mode` går före.
- Fyra nya val, alla av från början (idéer från EnergyWizard, egen kod):
  behovsanpassad sänkning vid dyr el, solvärme (kräver solcellseffektgivare),
  varmvatten efter vanor och baskorrigeringens minne i dygn. Tre har ett
  skuggläge som bara loggar vad regeln hade gjort.
- Varmvattenvanor visar hur många dygn som samlats under inlärningen.
- Prisflytt under pumpens el och kostnad: vad samma kWh hade kostat till
  periodens snittpris minus vad de kostade. Mäter tidpunkten, inte minskad
  förbrukning.
- Sidfoten visar ungefärligt antal installationer senaste 14 dagarna, från
  GitHubs klonstatistik. Inget skickas från din installation.

## 0.2.48

- Elpatronbegränsningen slår inte längre om för enstaka kvartspriser: en
  begränsning hålls minst 45 minuter och släpps när priset är tydligt lägre
  (15 procentenheter under dyrgränsen, eller 10 % under i absolut läge).
  Billigt pris, förvärmning och för kallt inne eller ute släpper den direkt.
- Föreslår entydigt identifierade inställningsentiteter för varmvatten och
  max eltillsats på den valda myUplink-pumpen. Förslag används först efter
  ditt val och sparas eller aktiverar inte styrning automatiskt.
- Behåller manuella val och visar när entiteten saknas eller är tvetydig.

## 0.2.47

- Peters molnlarmlista kan visa aktiv status för samma myUplink-pump när
  HA saknar larmstatusgivare, till exempel F370. Molnstatus visas med
  lästid och påverkar inte automatikens larmspärr.
- Ofullständig eller motsägelsefull larmlista ger osäker status. Molnhämtning
  sker i bakgrunden så att en långsam anslutning inte blockerar HA-vyn.
- Semesterperioder väljs med datum- och tidslistor; tvetydiga eller
  obefintliga tider vid tidsomställning avvisas.
- Tydligare tal, grafer och datum i gränssnittet.

## 0.2.46

- Valfritt: styr vidare när en batterigivare är tyst. Tysta eller orimliga
  givare hoppas över så länge ett annat styrande rum rapporterar; är alla
  prioriterade rum tysta används övriga valda rum. Av som standard.
- Valfri automatisk baskorrigering: en bestående rumsavvikelse flyttar
  grundvärdet långsamt (1 steg per grad och dygn, högst ±2 steg som standard).
  Står still vid förvärmning, kamin, test, semester, larm och säkerhetsgränser.
  Nollställs när basförskjutningen ändras för hand.
- Prisregeln kan jämföra med dygnets egna priser (billigaste/dyraste andel)
  i stället för fasta kronor. Elpriset visas nu även när det inte styr.
- Valfria statussensorer i Home Assistant (`sensor.nibe_comfort_*`).
- Avisering i Home Assistant (och valfri notify-tjänst) när styrningen varit
  pausad längre än inställd tid; tas bort när styrningen fortsätter.
- Varning när en termostat används som rumsgivare, och när en givare hoppas över.
- Senaste larmkod visar hur länge koden åtminstone har stått oförändrad.
- Nytt kort "Var kommer elen ifrån?": husets el per timme från elnät, sol och
  batteri. Pumpens fördelning och värdet av lokal el är uppskattningar,
  inte en verifierad besparing. Saknat eller motstridigt underlag visas inte som noll.
- Valfri prisstyrning av varmvatten och begränsning av max eltillsats.
  Återställningsplanen sparas före skrivning och återläsning krävs; vid
  avbrott kan återställning misslyckas och pumpen måste kontrolleras.
  Användaren kan bekräfta fysisk kontroll och stänga av begränsningen.
- Larmkodstexter är möjliga F-serietolkningar, inte bekräftade för alla modeller.

## 0.2.45

- myUplink-anrop identifieras med NIBE Comforts User-Agent för att undvika
  Cloudflare Error 1010 mot standardklienter.
- Fel vid anläggningsupptäckt returneras som JSON/422 i stället för en
  ingress-genererad 502-webbsida.

## 0.2.44

- Peters förslag integrerat: modernare ljus/mörk design, statusetiketter,
  mätare och tidslinjer samt semester-snabbval som inte sparar automatiskt.
- Driftläge skiljs från numeriska räknare på bland annat F370.
  Samma kontroll används för varmvatten, elpatron och larmvyn.
- Modeller utan larmstatusgivare visar senaste larmkod som osäker historik,
  aldrig som bekräftat aktivt larm. Tillbehörsmodulers koder används inte.
- Larm- och elpatrongivare med avslutande myUplink-parameter-ID hittas.
  Flera matchningar förblir osäkra och används inte som gissning.
- Sparad rumsordning bevaras så att oförändrade val inte visas som osparade.
  Pumpvärden visas med decimalkomma och kompressorstatus visas i larmvyn.

## 0.2.43

- Hämta anläggningar och enheter direkt i larmvyn med bara myUplink
  client ID och client secret. System-ID och device-ID behöver inte
  letas upp i developer-portalen eller Swagger.
- Välj och spara molnpump efter bekräftelse. Upptäckten ändrar aldrig
  sparat pumpval; nya val kontrolleras på nytt och består efter omstart
  för samma klientuppgifter. Manuella ID:n behålls.
- Guiden för konfigurering uppdaterad. Upptäckt och pumpval skickar
  ingen kvittering och ändrar inte Home Assistants pumpstyrning.
- Kvitteringsbegäran binds till anläggning och enhet som användaren
  bekräftat. Ett ändrat molnpumpval i en annan flik spärrar gamla begäranden.

## 0.2.42

- Ny utfällbar konfigurationsguide i myUplink-larmvyn för client ID,
  client secret, system-ID och device-ID.
- Förklarar skillnaden mellan Home Assistants callback-inloggning och
  tilläggets client credentials-flöde, som inte använder någon callback.
  Befintliga HA-klientuppgifter kan provas utan att ändra callback;
  tokenflöde och behörigheter måste verifieras separat.
- Användarguiden beskriver läsanrop för att hitta rätt moln-ID:n och
  felsökning av 401/403. Ingen ändring av pumpstyrning eller kvittering.

## 0.2.41

- Valfri direktanslutning till myUplinks publika API visar aktiva larm för
  uttryckligen konfigurerat system-ID och device-ID. Client ID och client
  secret anges i tilläggets konfiguration, aldrig i webbsidan.
- Manuell kvittering av aktivt larm 229 erbjuds endast om API:t lämnar ett
  entydigt numeriskt larm-ID som matchar det dokumenterade reset-anropet.
  UUID spärras: API-dokumentationens larmlista anger UUID medan reset anger
  heltal. Larmkod används aldrig som ersättning och kompatibilitet med
  användarens F730 är ännu inte verifierad.
- Kvittering kräver samtycke, ny kontroll av larmet och loggning före anrop.
  Samtidiga anrop och nya försök inom två minuter spärras. Inga automatiska
  återförsök görs; ett accepterat molnanrop visas inte som ett släckt pumplarm.

## 0.2.40

- Ny larmvy för den valda pumpen visar aktuell larmkod, driftvärden,
  rumstemperaturer och börvärden med tydliga osäkerheter och NIBEs åtgärdsråd.
- Vid bekräftat larm 229 avvaktar automatiska kurv- och termostatändringar.
  Pumptest kan inte startas med bekräftat aktivt larm. Återställning av ett
  redan startat test eller avslutad semesterperiod behålls.
- Termostatbegränsningen kan pausas från larmvyn efter bekräftelse, utan att
  ändra befintliga börvärden eller öppna ventiler. Pumpens larm kvitteras
  inte: ingen verifierad återställningstjänst finns i anslutningen.

## 0.2.39

- Ny inställning **Högsta ålder på kaminens rumsvärden**
  (`fireplace_max_age_minutes`, standard 15 minuter som tidigare). Rumsgivare
  som bara rapporterar vid ändring, till exempel Sonoff SNZB-02D, kan vara
  tysta i timmar när rummet är stabilt. Med 15 minuter var kaminanalysen då
  otillgänglig trots stabila rum.
  Gränsen blir aldrig längre än den vanliga mätvärdesgränsen. Befintliga
  installationer behåller 15 minuter.
- Hjälptexten beskriver osäkerheten med äldre avläsningar: uteblivna
  rapporter är inte bevis för stabil temperatur. Otillgängliga värden
  godtas inte och den vanliga temperaturstyrningens åldersgräns är oförändrad.

## 0.2.38

- Elpatronvyn räknar en effektgivare som står still som giltig (#37).
  myUplink rapporterar bara när värdet ändras, så en avstängd elpatron gav
  en enda historikrad och visades som okänd med 0 av 24 timmar täckta.
  Nu gäller registrerade 0 kW fram till nästa tillstånd eller periodens slut.
  Okända, otillgängliga och ogiltiga värden bryter perioden; saknad historik
  fylls inte med nollor.
- Effekter över noll behåller gränsen på 15 minuter mellan rapporter och
  extrapoleras inte efter sista avläsningen. Pumpens totala elmätning och
  energiberäkning är oförändrade. Rättningen bygger på Peters förslag
  och är avgränsad till issue #37.
- Granskade delar av Peters avbrottsförslag: vid otillgänglig kurvförskjutning
  väntar kurv- och termostatstyrningen med tydligt besked i upp till
  30 minuter, sedan visas ett pausfel. Gamla pumpvärden och mål visas
  inte som aktuella; fel i styrande rumsgivare döljs inte.
- En oförändrad rumstemperatur kan bekräftas av färska rapporter från
  samma HA-enhet och samma integrationspost. Otillgängliga givare
  förblir ogiltiga. Saknade styrande rum hoppas inte över, kaminens
  kortare åldersgräns och valideringen vid sparande behålls.

## 0.2.37

- Rumsregeln använder medelvärdet av den senaste timmens avläsningar av
  det styrande snittet i stället för enbart senaste värdet. Givare med
  heltalsupplösning som hoppar 1–2 °C mellan rapporterna flyttar inte
  längre förskjutningen varje intervall. Varaktiga ändringar slår igenom
  inom ungefär en halvtimme. Ändringsloggen visar timmedlet.
- Nytt **Semesterläge**: ange från- och till-tid, så sätts pumpens Smart Home
  Mode till `vacation`, automatiken pausas och pumpens tidigare läge återställs
  när tiden är slut. Perioden överlever omstart och kan avbrytas eller
  förlängas. Ny endpoint `PUT /api/vacation` och fältet `vacation` i
  `/api/status`.
- Granskningsrättningar: styrningen väntar på återläst återställning efter
  semester, gamla väljarlägen används inte som bekräftelse och pumptest
  kan inte överlappa semester. Sparade tider visas i formuläret utan att
  osparade datumändringar försvinner vid uppdatering.
- Kaminens kallrumsskydd behåller aktuell rumstemperatur även när
  rumsregeln använder timmedel. Befintliga inställningar är oförändrade;
  semesterläget kräver att du själv sparar en period.

## 0.2.36

- Ny vy **När går elpatronen?** visar elpatronens egen effekt, observerade
  körperioder, drifttid samt uppskattad el och kostnad per period och för
  de senaste 24 avslutade timmarna. Givaren upptäcks på vald myUplink-pump.
- Körperioder skiljs från observerade starter och stopp. Dataluckor ger
  okänd början eller slut, inte påhittade starter eller nollförbrukning.
  Effektsteg inom samma körperiod räknas inte som nya starter.
- Samtidigt driftläge, gradminuter, ute- och varmvattentemperatur visas
  när färsk historik finns. Det är sammanhang, inte en säker startorsak
  eller bevisad effekt av tilläggets styrning.
- Kostnaden använder sparad elpriskälla och historiska priser, med
  synlig datatäckning. Elpatronens el är en del av pumpens total, inte en
  extra kostnad att lägga ovanpå. Visningen ändrar inga pumpinställningar.
- Automatisk uppdatering, tydliga fel och en sidledes rullbar periodtabell
  för mobil. Ny läsbehörig endpoint `/api/auxiliary`.

## 0.2.35

- Automatisk elmätning kan nu använda NIBEs totala eleffekt
  (`EL Current power consumption`) när en ackumulerad elmätare saknas.
  Pumpens årsstatistik väljs inte längre som timmätare. Komponenteffekt,
  producerad värme och periodräknare används inte för automatisk summering.
- El och kostnad från W/kW-historik märks som uppskattade. Senaste effekt
  gäller till nästa rapport, med högst 15 minuter mellan rapporter.
  Dataluckor utelämnas och ingen förbrukning extrapoleras efter sista
  rapporten. Sparade manuella val och pumpstyrningen lämnas oförändrade.
- Rättat Safaris kryptiska ”The string did not match the expected pattern”
  när ingress returnerar en felsida eller ogiltig JSON. Nu visas en svensk
  förklaring med API-adress och HTTP-status; automatiska återförsök behålls.

## 0.2.34

- Elkortet använder automatiskt en entydig ackumulerad räknare för använd
  el från samma myUplink-enhet som din valda pumpanslutning. Status visar
  vilken entitet som används och om valet är automatiskt eller manuellt.
- Producerad värme, identifierade periodräknare och andra pumpar undantas.
  Flera möjliga räknare ger ett tydligt meddelande och kräver manuellt val,
  utan automatisk summering eller byte vid otillgänglighet.
- Sparade manuella elmätarval går före upptäckten. Välj **Automatiskt**
  och spara för att återgå till myUplink-upptäckt. Funktionen sparar inga
  inställningar själv och påverkar inte pumpstyrningen.

## 0.2.33

- Nytt kort **Pumpens el och kostnad** visar elanvändning och beräknad
  kostnad per timme för de senaste 24 avslutade timmarna. Välj och spara
  en ackumulerad elmätare för just pumpen under **Din värmepump**.
  Ingen mätare väljs automatiskt och befintlig styrning ändras inte.
- Kostnaden använder historiska priser från din sparade elpriskälla.
  Wh/kWh/MWh, valuta/kWh eller valuta/MWh, öre och negativa priser stöds.
  Timfördelningen uppskattas jämnt mellan mätarrapporter, högst två timmar
  isär. Endast avgifter och moms som finns i prisgivaren ingår.
- Styrbegäranden, återlästa ändringar och sparade inställningar markeras
  i graferna. Före/efter-listan visar observerad skillnad i el och kostnad,
  inte bevisad effekt eller besparing.
- Producerad värme räknas inte som använd el. Identifierade periodräknare,
  räknaråterställningar, långa luckor och saknade priser ger synliga luckor
  eller tydligt märkta delsummeringar, aldrig påhittad nollförbrukning.
- Historiken hämtas bara för valda mätare med befintliga minnesgränser,
  serialisering och cache. Kortet är enbart läsning.

## 0.2.32

- Pumpens kurvförskjutning och rumstermostater får upp till 60 sekunder
  för Home Assistant-serviceanrop, så långsamma molnuppdateringar inte
  felaktigt behandlas som omedelbart misslyckade. Tidsgränsfel anger
  väntetiden tydligt. Läsningar behåller sin tidigare tidsgräns.
- Hysteres minskar pendling när önskad kurvförskjutning ligger nära
  gränsen mellan två pumpsteg. Befintligt steg behålls tills det önskade
  värdet ligger tydligt närmare nästa steg. Säkerhetsgränser gäller som
  vanligt.

## 0.2.31

- Lägsta och högsta kurvförskjutning får en tydlig egen del i
  inställningarna. En nådd gräns länkar direkt dit. Befintliga gränser
  behålls; nya värden används först när du sparar. Pumpens egna gränser,
  maximal ändring per gång och väntetid gäller fortfarande.
- Översikt, hjälptexter, planeringsmeddelanden och prisfel följer vald
  elpriskälla. Nord Pool visar inte Tibbers husmätare. Enegics
  förbrukningsmätning är separat och hämtas inte automatiskt.
- Ett fördröjt översiktssvar från den tidigare elpriskällan visas inte
  efter byte. En pågående dashboardhämtning följs av en ny hämtning
  när inställningarna ändras, utan överlappande anrop.

## 0.2.30

- Förvärmningens valfria pris- och historikanalys körs i en enda
  bakgrundsarbetare och blockerar inte längre styrloopens nya avläsningar.
  Saknad, utgången eller felaktig plan ger vanligt temperaturmål och en
  synlig förklaring. Ny konfiguration använder aldrig en gammal plan.
  Aktuellt elpris kontrolleras även när en bakgrundsplan finns.
- Temperaturer och övriga enhetsvärden i inställningarna hämtas löpande
  i stället för bara när sidan öppnas. Osparade val behålls.
- Webbförfrågningar får en explicit tidsgräns även för svaret. När sidan
  återfår fokus eller återansluter avbryts fastnade statusläsningar och
  en ny hämtning görs. Tunga historikanrop dupliceras inte av detta.
- Basimagen hämtas från den publika ECR-spegeln av officiella
  Python 3.12 Alpine. Detta undviker den Docker Hub-anslutning som gav
  nätverkstimeout vid uppdatering; bygget kräver fortfarande nätverk och
  lediga värdresurser. Ingen garanti mot annan minnesbelastning i HA.

## 0.2.29

- Tydligt val av **Tibber** eller **Nord Pool** som elpriskälla. Tibber är
  standard även vid uppdatering av befintliga installationer; sparade
  givare och inställningar behålls. Nord Pool används först efter eget val
  och sparande. Upptäckt byter aldrig källa automatiskt.
- Elprisstyrning utan Tibber, exempelvis med Enegic som förbrukningsmätare
  och `sensor.nord_pool_se3_aktuellt_pris` som prisgivare. Entydiga aktuella
  Nord Pool-prisgivare föreslås när Nord Pool är vald; flera elområden eller hem kräver val.
- Förvärmning och prisgraf kan använda HACS Nord Pools tidsstämplade
  `raw_today`/`raw_tomorrow` eller den officiella Nord Pool-integrationens
  prisåtgärd för SE1–SE4. Åtgärdens MWh-priser anpassas till vald givares
  kWh/MWh-enhet. Moms och avgifter läggs inte till.
- Framtidspriser följer vald givare, även vid byte. En vald Nord Pool-givare
  använder aldrig ett annat hems Tibber-priser. Otillgängliga prisgivare
  stoppar förvärmning även när en tidigare plan finns i cache.
- Kvarts- och timpriser stöds med tidszoner och validerade sammanhängande
  perioder. Morgondagens priser hämtas först när de är tillgängliga.
  Saknas kommande prisdata visas orsaken; regeln för priset just nu är separat.
- Hjälptexter förklarar skillnaden mellan Enegic-förbrukning och Nord Pool-pris.
  Stödet är verifierat med testdata, inte på en fysisk Enegic/Nord Pool-installation.
  Ingen separat Enegic-mätaröversikt eller Enegic-API-anslutning läggs till.

## 0.2.28

- Samtidiga läsningar av samma underlag delar en pågående hämtning.
  Ingress, lokalt API och förvärmning använder samma cache. Historikanrop
  till Recorder körs ett i taget och cacheminnet begränsas till 24 varianter.
- Husmodellen hämtar temperaturhistorik högst ett dygn per anrop.
  Efter första inläsningen uppdateras nya timmar med två dygns överlapp,
  utan att hämta hela veckan igen. Sparade timvärden behålls.
- Historiksvar över 8 MiB stoppas före JSON-avkodning med ett tydligt fel,
  i stället för att riskera en stor minnestopp. Väntan på redan pågående
  hämtningar är tidsbegränsad och ett misslyckat försök kan göras om.
- Webbgränssnittets tunga uppdateringar överlappar inte längre.
  Upprepade uppdateringar samlas till en ny hämtning efter den pågående,
  så att ändringar inte tappas bort. Styrreglerna är oförändrade.

## 0.2.27

- Valfri braskamin med val av temperaturkällor i kaminrum. Försiktig
  automatisk upptäckt jämför snabb lokal uppvärmning med övriga rum och
  visar misstänkt extravärme, aldrig säker eldning.
- Sparar observerade förlopp över omstart. Efter tre avslutade förlopp
  med samma rumsval visas typisk lokal varaktighet och samtidiga
  temperaturförändringar i rummen. Avbrott och osäkra förlopp undantas.
- Misstänkta perioder markeras i husmodellens graf och ändringsloggen och
  undantas, med efterperiod, från pumpinlärningen. Temperaturprognosen
  pausas medan fortsatt extravärme är okänd.
- Bestående misstänkt extravärme ger ett extra bidrag på −1 kurvsteg
  om styrande snitt inte är under vanligt mål minus toleransen. Bidraget
  tas bort vid kallare rum, saknade avläsningar eller avslutad period.
  Vanliga intervall, gränser och huvudstopp gäller. Prioriteringar ändras inte.
- Kaminanpassningen är av tills du väljer rum, bekräftar och sparar.
  Osäker upptäckt och risken för kallare övriga rum förklaras tydligt.

## 0.2.26

- Förklarar förvärmning som att lagra lite värme före dyra timmar och låta
  huset svalna försiktigt under dyrperioden. Elpriskortet länkar direkt till
  inställningen och skiljer kommande priser från en givare med priset just nu.
- Visar vanliga och tillfälliga temperaturmål med dina valda värden, tydligt
  märkta när de inte sparats. Fasta prisgränser och extra kurvpåverkan samlas
  under avancerat. Alla inställningar och styrregler är oförändrade.
- Förtydligar att faktisk temperatur och besparing inte garanteras och att
  termostatbegränsningen kan bromsa förvärmningen.

## 0.2.25

- Misslyckade eller obekräftade termostatförsök kan upprepas efter ordinarie
  30 minuter. Värden återläses först; ändrade börvärden och mål skrivs inte
  över av återförsök. Bekräftade begränsningar behåller spärren per varm period.
- Pumpens återläsning och återförsök efter det inställda ändringsintervallet
  visas tydligare, även efter kommunikationsfel. Behovet räknas om, inte
  gamla kommandon. Varningen för varma rum behålls utan ny spärr.
- Temperaturer och sparade inställningar uppdateras automatiskt utan att
  fastna bakom långsamma styranrop. Mål från andra flikar synkas utan att
  egna osparade ändringar försvinner. Kontaktfel återhämtas automatiskt och
  inaktuella avläsningar visas inte som aktuella.

## 0.2.24

- Rumsöversikt och temperaturhistorik grupperas efter Home Assistants
  områden. Varje rumskort visar temperatur, förändring under dygnet och
  termostatändringar som hör till rummets valda klimatentitet.
- Kurvförskjutning märks som gemensam husstyrning i stället för att tillskrivas
  ett enskilt rum. Saknad rumstilldelning och fel vid uppslag visas tydligt.
- Inga ändringar av rum, aktivering eller temperaturmål görs automatiskt.

## 0.2.23

- Temperaturmålet märks nu tydligt som mål för prioriterade rum när sådana
  valts. Texten visar att målet gäller deras snitt; utan prioritering gäller
  det snittet av alla valda rum.
- Förtydligar måltexten direkt i rumsväljaren och uppdaterar förklaringen
  högst upp. Styrningen är oförändrad: prioriterade rum väger lika och
  kurvförskjutningen påverkar hela huset.

## 0.2.22

- Ingen extra väntetid enbart för att tillägget startas om eller uppdateras.
  Pump och termostater använder tidpunkten för senaste sparade styrförsök
  och återläser giltiga HA-värden innan de kan ändra något.
- Faktiskt minsta intervall mellan försök behålls, även efter timeout och
  bekräftad återläsning. Pågående begäranden och termostatens spärr per varm
  period överlever omstart. Ingen omstart används som genväg runt dessa skydd.
- Termostatstatus skiljer på återstående intervall och redan begränsad varm
  period. Inga aktiveringsval eller sparade börvärden ändras av uppdateringen.

## 0.2.21

- Lugnare vardagsvy med genvägar till översikt, varmvatten, rum/historik,
  inställningar och ändringslogg. Begripliga introduktioner och en utfällbar
  guide för måltemperatur, kurvförskjutning och bekräftad återläsning.
- Fördjupning kan fällas ut för väder-/prisunderlag, teknisk värmekurva,
  husmodell, varmvattenhistorik, beslutsförklaringar och elförbrukning.
  Alla funktioner finns kvar. Aktuellt läge, larm, övertemperaturvarningar,
  huvudgrafer och kritisk termostatinformation döljs inte.
- Diagram ritas om till rätt bredd när informationen öppnas, utan nytt
  styranrop. Rensade diagram efter ett fel återupplivas inte av utfällning.
  Ogiltiga fält i stängda inställningsdelar öppnas inför rättning.
- Samma inställningar, samtycken, sparrad och reglering som tidigare.
  Ingen automation aktiveras och inga sparade värden ändras av designen.

## 0.2.20

- Egen dygnsgraf per vald termostat med uppmätt temperatur och historiskt
  börvärde. Rumsfiltret styr både grafer och relevant ändringslista.
- Kurv- och termostatbegäranden markeras på samma tidsaxel. Listan skiljer
  begäran, accepterat serviceanrop, återläsning, fel och utebliven bekräftelse.
  Kurvobservationer visas separat utan att tillskrivas en obekräftad orsak.
- Vid pumpbeslut visas loggade bidrag från rum, ute och elpris (även noll),
  mätvärden vid beslutet samt förvärmning/sparläge. Termostatbeslut visar
  övertemperatur och mål, inte en påhittad direkt elprispåverkan.
- Historiken hämtar periodens beständiga logg inklusive länkade begäranden
  utanför perioden, inte bara de senaste 100 posterna. Loggfel visas tydligt
  utan att kasta bort tillgänglig temperaturhistorik. Inga styrregler ändras.

## 0.2.19

- Stöd för climate-termostater som inte rapporterar den valfria
  `target_temp_step`, exempelvis Liljebagge. Målet skickas exakt inom
  rapporterade gränser utan gissad steglängd. Saknad steglängd visas i status.
  Rapporterad steglängd valideras som tidigare; återläsning och alla övriga
  skydd behålls, inklusive utebliven bekräftelse om målet inte återläses.
- Sparrad högst upp i inställningarna följer med när du rullar. Visar vilka
  inställningar som ändrats, pågående sparande, resultat och fel nära knappen.
  Samma validering och aktiveringsbekräftelser gäller för båda sparknapparna.

## 0.2.18

- Rumsvalet visar separat antal termostater och givare samt namn och ID för
  valda separata givare, även när sökningen döljer deras kort.
- Knapp för att uttryckligen avmarkera separata givare och behålla termostater.
  Inget tas bort automatiskt; ändringen sparas först med Spara inställningar.
- Om termostatbegränsningen blockeras visas exakt vilka givare som behöver
  avmarkeras. Tomt rumsval får ett separat fel. En termostats sensor-entitet
  förväxlas inte med dess styrbara climate-entitet.

## 0.2.17

- Nytt rumsval med sökning, tydliga temperaturkort och termostater först.
  Befintliga givare och prioriterade rum behålls. Separata givare kan visas.
- Markera vilken vald termostat som är närmast värmepumpen. Markeringen är
  enbart information, inte prioritering eller undantag från begränsningen.
- Valfri **Begränsa övertemperatur med termostater**, av från början.
  Vid minst 0,5 °C över rumsmålet sänks ett högre börvärde till målet.
  Lägre börvärden höjs aldrig och driftlägen ändras inte. Kräver valda
  climate-termostater i värmeläge, giltiga färska värden och skrivbart mål.
- Huvudstopp, pumptest, 30 minuters intervall/omstartsskydd och högst ett
  försök per varm period skyddar styrningen. Försök sparas före skrivning;
  återläsning, fel och utebliven bekräftelse loggas per rum.
  Avstängning återställer inte tidigare ändrade börvärden.

## 0.2.16

- Nytt komfortkort **Varför blir inte rummet varmt?** under startsidan.
  Visar kalla styrande rum och om en kopplad termostat är avstängd eller
  inställd under ditt mål. Saknade eller flertydiga börvärden anges tydligt.
  Koppling sker bara direkt eller till en entydig termostat på samma HA-enhet.
- Efter en bekräftad höjning jämförs rumstemperaturerna vid höjningen med
  aktuella värden. Tidiga observationer markeras; historikluckor, sänkning
  efter höjning och loggfel hanteras utan påhittade resultat.
- Råd att kontrollera kalla rums termostater när andra rum redan är varma,
  samt förklaring om säkerhetsgränsen begränsar mer värme. Kortet är
  rådgivande och ändrar inte styrning, ventiler eller inställningar.

## 0.2.15

- Varning högst upp om ett annat valt rum når 2 °C över målet vid prioriterad
  styrning. Rummets namn, temperatur, avvikelse och uppmätt timförändring
  visas, även när automatiken planerar att höja för prioriterade rum.
  Detta är en varning, inte ett automatiskt stopp.
- När mer eller mindre värme begärs men säkerhetsgränsen stoppar nästa
  steg visas **Övre gränsen nådd** eller **Nedre gränsen nådd**, i stället
  för det missvisande **Ingen behövs**. Beräknad förskjutning före
  begränsning och aktuell gräns visas. Gränser ändras aldrig automatiskt.

## 0.2.14

- Välj valfritt 1–2 **prioriterade rumsgivare** i inställningarna. Deras
  snittemperatur styr mot ditt mål. Övriga valda rum visas för uppföljning,
  men påverkar inte styrningen. Utan prioritering fortsätter allt som tidigare.
- Startsidan visar både styrande snitt och snittet för alla valda givare.
  Rumslistan visar varje temperatur, avvikelse från målet och uppmätt
  förändring senaste timmen. Förändringen är ingen prognos eller garanti
  för vad pumpen har orsakat; förskjutningen påverkar hela huset.
- Husmodellen, förvärmningen och värmeplanen följer samma styrande rum.
  Ogiltiga prioriterade givare pausar styrningen. Ett fel i ett rum som
  bara övervakas markeras men stoppar inte prioriterad styrning.
- Befintliga inställningar behålls utan automatisk prioritering.

## 0.2.13

- Oförändrade rumstermostater kan nu verifieras via färska rapporter från
  samma Home Assistant-enhet, även utanför myUplink-integrationen.
  Exempelvis kan LK-termostatens temperatur vara oförändrad medan dess
  separata temperaturgivare fortsätter rapportera. Snittemperaturen
  försvinner då inte på grund av termostatens gamla tidsstämpel.
  Otillgängliga termostater och enheter som helt slutat rapportera
  blockerar fortfarande styrningen.

## 0.2.12

- Startsidan uppdateras direkt när appen blir synlig igen eller nätverket
  återkommer, utöver den löpande statusuppdateringen var 15:e sekund.
  Överlappande statusanrop undviks och gamla avläsningar markeras tydligt.
- Giltiga temperaturer och kurvförskjutning visas oberoende av andra
  mätfel. Ett fel på pumpanslutningen tömmer inte längre rumstemperaturen.
  Automatiken pausar fortfarande vid fel; ogiltiga mätvärden visas inte.
- Utetemperaturen högst upp kommer från aktuell avläsning, inte prognosen.

## 0.2.11

- Aktuell kurvförskjutning och grundvärde visas tydligt högst upp i rutan
  **Nästa justering**, även när ingen justering behövs. Värdet uppdateras
  med senaste statusavläsningen.

## 0.2.10

- **Testa styrningen** är enklare att följa: en stor ruta säger vilket värde
  pumpen ska visa just nu, med *Före testet*, *Under testet* och *Pumpen
  rapporterar nu* sida vid sida. Om automatiken redan hade justerat bort från
  ditt grundvärde förklaras varför testet utgår från ett annat värde.
  Menyvägarna på pumpen ligger under en utfällbar rad.

## 0.2.9

- Ny utfällbar sektion **Testa styrningen** (KONTROLL). Knappen *Starta test*
  ändrar kurvförskjutningen ett steg i 10 minuter, visar steg för steg att
  Home Assistant skickat ändringen och att pumpen rapporterar tillbaka det nya
  värdet, och ställer sedan automatiskt tillbaka ursprungsvärdet. Automatiken
  väntar under testet. Instruktioner visar var du ser värdet på pumpens
  display och i myUplink-appen. Testet överlever omstart och skriver aldrig
  över ett värde som någon annan har ändrat under tiden.

## 0.2.8

- Versionsnumret visas längst ned i gränssnittet, så att det syns att en
  uppdatering från Home Assistant har installerats.

## 0.2.7

- Nytt kort **Ditt hus lär sig** efter värmeplanen. Tillägget sparar timvisa
  medelvärden för rum, ute och kurvförskjutning i `/data/learning.sqlite` (180
  dygn) och lär sig hur huset svarar: hur många grader ett kurvsteg ger på
  sikt, hur snabbt det märks och hur träffsäker modellen är. Status visas
  ärligt som *Lär sig*, *Grov bild* eller *Känner huset väl*.
- Graf över innetemperaturen senaste dygnet och modellens förutsägelse för
  nästa dygn längs värmeplanen och väderprognosen.
- **Förvärmning före dyra timmar** (av från början). Före tydligt dyra timmar
  enligt Tibber höjs måltemperaturen tillfälligt och under de dyra timmarna
  får det bli lika mycket svalare (0,1–1,5 °C, standard 0,5). Tills modellen
  är säker börjar förvärmningen 3 timmar före. Saknas priser eller blir något
  fel styrs huset som vanligt mot måltemperaturen.
- Förvärmning och sparläge syns i värmeplanen, i statusförklaringen och i
  ändringsloggen.

## 0.2.6

- Nytt kort **Varmvatten** direkt efter värmeplanen. En tank visar ungefär hur
  mycket varmvatten som finns kvar (pumpens egen uppskattning i minuter, annars
  laddgivaren BT6), med temperatur i toppen (BT7) och BT6, inställt behov och
  om pumpen laddar just nu eller när den laddade senast.
- Statistik över senaste veckan: hur många tappningar, vilka tider på dygnet de
  brukar ske (stapeldiagram per timme), stora tappningar som dusch eller bad
  och hur lång tid det tar innan tanken är laddad igen.
- Graf över tankens temperatur senaste två dygnen med markerade tappningar och
  skuggade laddningar, samt en lista över de senaste tappningarna.
- Varmvattennivån visas även på startsidan under de fyra rutorna.

## 0.2.5

- Enklare startsida. Överst visas bara det viktigaste: **Inne nu**, **Du vill
  ha** (ändra med − och + och tryck *Spara ny temperatur*), **Ute nu** med
  prognos för närmaste dygnet och **Nästa justering** – när och varför
  värmekurvan ändras. Under rutorna visas elpriset just nu och värmekurvans
  förskjutning.
- Värmeplanen börjar med listan över kommande och gjorda justeringar, följd av
  graferna. Därefter temperaturgrafer och pumpens drift.
- Inställningar (rum, pump, väder, elpris, automatik) och ändringsloggen ligger
  längst ner i utfällbara delar. Inställningarna fälls ut automatiskt så länge
  rum eller pumpanslutning saknas.

## 0.2.4

- Mörkt läge. Knappen **Tema** uppe till höger växlar mellan *auto*, *ljust*
  och *mörkt*. *Auto* följer Home Assistants tema (även när du byter tema medan
  sidan är öppen) och annars enhetens inställning. Valet sparas i webbläsaren.

## 0.2.3

- Kurvförskjutningsgrafen visar tydligt **när** värmekurvan kommer att
  justeras (streckad lila markering, t.ex. `13:45 ▲ 2→3`) och när den har
  ändrats – grön om automatiken gjorde det, orange om det var manuellt eller
  en annan automation.
- Planen simulerar automatikens regler: hela steg, största steg och minsta
  ändringsintervall.
- Ny lista *Justeringar*: kommande ändringar med orsak och gjorda ändringar
  senaste dygnet med källa.
- Mobilanpassat: ingen sidoscroll i Home Assistant-appen, graferna ritas i
  skärmens bredd.

## 0.2.2

- Nytt kort *Värmeplan · väder och elpris* med utetemperatur och prognos,
  Tibbers kvartspriser, faktisk och planerad kurvförskjutning.
- Uppskattad värmekurva från pumpens beräknade framledning.
- Temperaturgrafen kan visa ett rum i taget med termostatens börvärde.

## 0.2.1

- Kurvförskjutningen pausas inte längre felaktigt för att myUplink bara
  rapporterar ändrade värden.

## 0.2.0

- Golvvärmetermostater (`climate`) som rumsgivare, temperaturgrafer,
  SMHI-prognos, automatisk Tibber-upptäckt, pumpöversikt med larm, kompressor
  och el samt beständig ändringslogg.

## 0.1.0

- Första version: måltemperatur, rumsgivare, väder- och elprispåverkan på
  kurvförskjutningen via myUplink.
