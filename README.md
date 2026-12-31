<p align="center">
  <img src="https://raw.githubusercontent.com/joazif/ha-vhs-benesov/main/docs/logo-hacs.png" alt="VHS Benešov" width="320">
</p>

<p align="center"><strong>VHS Benešov – dálkové odečty vodoměru pro Home Assistant</strong></p>

<p align="center">
  Stav vodoměru, spotřeba za poslední úplný den, týden a měsíc a celá historie spotřeby<br>
  z portálu dálkových odečtů Vodohospodářské společnosti Benešov přímo v Home Assistantu.
</p>

<p align="center">
  <img alt="Verze" src="https://img.shields.io/github/v/release/joazif/ha-vhs-benesov?style=flat-square&color=00529c&label=verze">
  <img alt="Stažení" src="https://img.shields.io/github/downloads/joazif/ha-vhs-benesov/total?style=flat-square&color=00529c&label=sta%C5%BEen%C3%AD">
  <img alt="Marketplace" src="https://img.shields.io/badge/Marketplace-integrace-00529c?style=flat-square">
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-2026.9%2B-00529c?style=flat-square">
</p>

> [!WARNING]
> **Neoficiální integrace.** Nevytvořila ji Vodohospodářská společnost Benešov
> ani dodavatel portálu, není jimi vyvíjená ani podporovaná. Přihlašuješ se
> vlastními údaji na vlastní odpovědnost — autor nenese odpovědnost za to, co
> se s tvým účtem stane, ani za škody vzniklé používáním integrace. Logo patří
> Vodohospodářské společnosti Benešov.

## Co to umí

- **Stav vodoměru** a **spotřeba** za poslední úplný den, týden a měsíc, včetně **změny oproti
  loňsku**.
- **Vlastní statistika spotřeby** po hodinách pro grafy a Energy dashboard: celá historie od
  začátku dálkových odečtů a průběžné doplňování, každá spotřeba ve správném dni.
- **Víc měřidel:** každé přihlášení je samostatná služba.
- **Podružné vodoměry v domě:** zadávání odečtů ručně, přes API nebo z jiné entity a výpočet,
  **kde se ztrácí voda** (hlavní vodoměr proti podružným, větev proti bytům).
- Při vypršení nebo změně hesla nabídne Home Assistant nové přihlášení.

## Instalace

### Marketplace (doporučeno)

1. **Nastavení → Marketplace** (na Home Assistantu 2026.10 a starším **HACS**), vyhledej **VHS Benešov** a klikni **Instalovat**

   [![Otevřít v Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=joazif&repository=ha-vhs-benesov&category=integration)

2. Restartuj Home Assistant
3. **Nastavení → Zařízení a služby → Přidat integraci → VHS Benešov**

   [![Přidat integraci](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=vhs_benesov)

Ručně: zkopíruj `custom_components/vhs_benesov/` do `/config/custom_components/` a restartuj.

## Nastavení

Zadáš **login a heslo** z portálu dálkových odečtů a vybereš:

- **Jednotky objemu:** litry (výchozí) nebo m³ pro stav vodoměru a spotřeby.
- **Stáhnout historická data:** výchozí Ano, běží na pozadí několik minut.

Později jde v **Nastavení → Zařízení a služby → VHS Benešov → ⚙** změnit počet
měsíců pro srovnání s loňskem (1, 3 nebo 6), **jednotky objemu** (litry jsou výchozí, nebo m³),
**zdroj hlavního vodoměru** pro bilanci podružných vodoměrů (portál, nebo ručně) a **jednotku
odečtů** (litry, nebo m³ jako na číselníku). Tamtéž se nastavuje **fakturační období**
(viz níže).

### Jednotky

Volba **Jednotky objemu** nastaví litry nebo m³ všem senzorům s vodou najednou (stav vodoměru,
spotřeby, změna, části dne); převod hodnot i statistik dělá Home Assistant. U jednotlivé
entity jde jednotku změnit i v jejím nastavení (⚙ → Jednotka měření) a integrace ji při
restartu nepřepíše, přenastaví ji jen při změně volby.

Volba **Jednotka odečtů** platí zvlášť pro zadávání odečtů a senzory stavu vodoměrů
(*Nový odečet*, *Stav vodoměru*, *Stav při posledním odečtu podružných*, první odečet při přidání vodoměru).
V **m³** se odečet opisuje jako na číselníku: kubíky z koleček, desetinná čárka a ručičky,
např. `4473,925`. Spotřeba a ztráty zůstávají v jednotkách objemu, akce `record_reading`
je vždy v litrech.

### Víc měřidel

Další měřidlo přidáš v **Zařízení a služby → VHS Benešov → Přidat službu**. Služba se
identifikuje **číslem měřidla**, které portál ukáže po přihlášení: stejné měřidlo pod druhým
loginem se odmítne, jiné se přidá jako samostatná služba s vlastními entitami
i historií. Při novém přihlášení (změna hesla) se odmítne login jiného měřidla, aby se
vodoměry nezaměnily.

## Senzory

Zařízení se jmenuje podle čísla měřidla. Názvy se na stránce zařízení řadí abecedně zároveň
logicky: stav, poslední odečet, srovnání s loňskem, den, týden, měsíc. Objemy se zobrazují v jednotce, kterou jsi
zvolil (výchozí litry, viz Jednotky); atributy s `_m3` v názvu jsou vždy v m³.

| Senzor | Stav | Atributy |
|---|---|---|
| Aktuální stav vodoměru | `912 027 l` (`912,027 m³`) | `stav_k_datu`, `stav_k_casu`, `cas_stavu` |
| Poslední odečet | datum a čas | `zverejneno`, `zpozdeni_hodin` |
| Proti loňsku – 3 měsíce | `o 68 % víc (+27 000 l)` | `obdobi`, `spotreba_m3`, `loni_m3`, `zmena_procent`, `zmena_litry` |
| Proti loňsku – tento měsíc | `o 15 % méně (−1 840 l)` | `obdobi`, `spotreba_m3`, `loni_m3`, `zmena_procent` |
| Spotřeba – poslední den | `875 l` | `den` |
| Spotřeba – tento týden | `1 581 l` | — |
| Spotřeba – v tomto měsíci | `20 751 l` | — |

- **Poslední odečet** má atributy `zverejneno` (kdy integrace nový odečet poprvé uviděla) a
  `zpozdeni_hodin` (o kolik později, než byl odečten). Ukazují, jaké zpoždění portál zrovna má.
  Poprvé po instalaci se čas zveřejnění neví a atributy se objeví až u dalšího odečtu.
- **Aktuální stav vodoměru** je stav z číselníku na hlavní stránce portálu, tedy stejné číslo
  jako u *Poslední odečet*. Je to jen ukazatel aktuálního stavu bez `state_class`, takže
  si Home Assistant k němu nevede vlastní dlouhodobou statistiku. Ta by byla kvůli zpoždění
  portálu o hodiny až půl dne posunutá. Pro grafy a Energy dashboard slouží statistika spotřeby
  (viz Historie spotřeby).
- **Spotřeba – poslední den** je součet čtyř šestihodinových kroků posledního dne, který portál
  zná celý. Který den to je, ukazuje atribut `den` a v Diagnostice senzor *Poslední den*.
- **Spotřeba – tento týden** se počítá od pondělí do posledního dne, který portál zná, včetně
  neúplného, takže do dalšího odečtu ještě roste.
- **Proti loňsku – 3 měsíce** srovnává poslední úplné měsíce se stejnými měsíci o rok
  dřív (např. `7–9/25 vs 7–9/26` v atributu `obdobi`), jednou větou se znaménkem v jednotce
  z nastavení. Měsíc posledního odečtu je neúplný a nepočítá se, proto se hodnota mění jen
  jednou za měsíc. Počet měsíců (1, 3 nebo 6) jde změnit v nastavení a název senzoru se podle
  něj upraví; 12 nejde, portál nabízí jen 24 měsíců. Čísla pro automatizace jsou v atributech:
  `zmena_procent`, `zmena_litry`, `spotreba_m3` a `loni_m3`.
- **Proti loňsku – tento měsíc** se mění každý den: spotřeba od 1. dne měsíce do posledního
  úplného dne proti týmž dnům loni (např. `1.–27. 10. 25 vs 1.–27. 10. 26`). Počítá se ze
  statistiky spotřeby, takže potřebuje staženou historii. Prvních pár dní v měsíci hodně kolísá.
- Obě srovnání jsou bez dat za loňský rok `unknown`.
- Čas z portálu je místní. *Poslední odečet* je časové razítko, jeho tvar určuje tvůj profil.

### Ovládací prvky

- **Aktualizovat:** stáhne všechna data hned (i když se odečet nezměnil), nejvýš jednou za minutu,
  a přepočítá ztráty podružných vodoměrů.
- **Stáhnout historii:** znovu načte celou historii do statistik, nejdřív za den (viz níže).

### Diagnostika

| Entita | Stav | Atributy |
|---|---|---|
| Poslední den | `28. 9. 2026` | — |
| Poslední den `00–06 h`, `06–12 h`, `12–18 h`, `18–24 h` | `65 l`, `282 l`, `270 l`, `258 l` | `den`, `prumer_l`, `dnu_v_prumeru`, `podil_dne_procent` |
| Poslední kontrola portálu | `30.09.2026 14:05` | `cas`, `posledni_pokus_uspesny`, `posledni_stazeni_dat`, `interval_kontroly_hodin` |
| Stav historie | `hotovo` | `dokonceno`, `zapsano_do`, `postup`, `postup_procent`, `od`, `do`, `zaznamu`, `poznamka` |

**Části dne** ukazují litry v šestihodinovém kroku za poslední úplný den. `prumer_l` je průměr
téže části dne z posledních až 30 úplných dnů (noc se srovnává jen s dřívějšími nocemi), takže
vidíš, jestli je den neobvyklý. Šestihodinový krok je hrubý a **nepozná malý stálý únik** od
jedné sprchy nebo pár spláchnutí. *Poslední kontrola portálu* zůstává dostupná i po
neúspěšném stažení, právě tehdy je vidět, že poslední pokus selhal.

## Podružné vodoměry a ztráty

Pro domy, kde za hlavním vodoměrem VHS jsou další vodoměry (společné pro část domu, bytové).
Integrace k nim ukládá odečty a počítá, jestli voda, kterou naměřil vodoměr, odpovídá součtu
vodoměrů pod ním.

**Přidání:** **Zařízení a služby → VHS Benešov → ⋮ → Přidat podružný vodoměr**. Zadáš:

- **Název** (např. *Společný 1. patro*, *Byt 2*),
- **pod kterým vodoměrem je**: hlavní, nebo jiný podružný, takže jde postavit celý strom
  (hlavní → společný → byty),
- **odkud bere stav**: *ručně nebo přes API*, nebo *z jiné entity* (např. pulzní čidlo na ESP);
  entitu a **posun** v litrech (když neukazuje přesně číslo z číselníku) vybereš v dalším kroku,
- nepovinně **první odečet** (v jednotce odečtů) s **datem a časem** (např. z fotky číselníku),
- nepovinně **sériové číslo** vodoměru (ukáže se u zařízení).

Každý podružný vodoměr je samostatné zařízení pod hlavním vodoměrem. Úprava i smazání jsou
u něj v nabídce ⋮. Zařízení má:

| Entita | Druh | Co dělá |
|---|---|---|
| Stav vodoměru | senzor | stav z posledního odečtu (v jednotce odečtů); atributy `cas_odectu`, `zdroj`, `pocet_odectu` |
| Čas posledního odečtu | senzor | kdy byl vodoměr naposledy odečten |
| Nový odečet | políčko | sem napíšeš nový stav, po zápisu se vyprázdní |
| Datum odečtu | políčko | jen pro odečet zapisovaný zpětně; prázdné = dnes |
| Čas odečtu | políčko | jen pro odečet zapisovaný zpětně; prázdné (i datum) = teď |
| Zapsat odečet | tlačítko | uloží odečet a obě políčka vyprázdní |

**Graf:** *Stav vodoměru* má dlouhodobou statistiku podle **času odečtu**, ne času zápisu, takže
zpětně zadaný odečet (např. z fotky) je v grafu historie na správném místě, po hodinách. Mezi
odečty graf drží poslední známý stav.

Hlavní vodoměr má totéž pod názvy *Stav pro výpočty*, *Stav pro výpočty – čas*, *Nový ruční
odečet*, *Datum ručního odečtu*, *Čas ručního odečtu* a *Zapsat ruční odečet*, navíc tlačítko
**Nahrát data z portálu** (viz [Hlavní vodoměr](#hlavní-vodoměr-portál-nebo-ručně)).
Senzory stavu mají atributy `cas_stavu` („9. 12. 11:43“), `zdroj` a `zdroj_text`; hlavní
i `popis` („ruční odečet 9. 12. 11:43“) a `nova_data_z_portalu`.

**Zadání odečtu** v jednotce odečtů: v litrech je číselník `41,681 m³` = `41681`, v m³ se
píše `41,681`. Desetinná čárka nebo tečka podle jazyka telefonu či prohlížeče.

- **Ručně:** do *Nový odečet* napíšeš číslo z číselníku a stiskneš **Zapsat odečet**.
- **Ručně se zpětným časem** (např. z fotky): navíc vyplň **Datum odečtu** a **Čas odečtu**
  (samotný čas platí pro dnešek, samotné datum nestačí). Vyplněná políčka bez zápisu se po
  15 minutách vymažou, aby rozepsaný odečet nezůstal viset.
- **Přes API, automatizaci nebo skript:** akce `vhs_benesov.record_reading` na políčko *Nový
  odečet* zapíše odečet hned, s volitelným **časem odečtu**, třeba kdy vznikla fotka číselníku:

  ```bash
  curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"entity_id": "number.byt_2_novy_odecet", "value": 45205, "time": "2026-12-02 22:40"}' http://homeassistant.local:8123/api/services/vhs_benesov/record_reading
  ```

- **Z jiné entity:** stav se vezme sám vždy, když zadáš odečet jiného vodoměru (u odečtu se
  zpětným časem z historie entity).
- Nový odečet téhož vodoměru do 30 minut od předchozího ho nahradí (oprava překlepu).
  Výjimkou je výměna vodoměru: když stav klesne pod 90 % předchozího, zůstanou oba odečty.
- `vhs_benesov.delete_reading` smaže odečet z daného času (do minuty), bez času poslední;
  když tam žádný není, ohlásí chybu. Spolu s ním zmizí i odečet z entity, který se k němu
  automaticky doplnil.
- Malý pokles stavu (nepřesně přečtený odečet) se v grafu nebere jako výměna vodoměru.

**Kola a ztráty:** odečty, mezi kterými neuplyne víc než hodina, tvoří jedno *kolo* (jedno
obejití vodoměrů). Každý vodoměr, pod kterým jsou další, má senzor **Ztráta** v litrech:

```
ztráta = přírůstek vodoměru − součet přírůstků vodoměrů pod ním   (mezi posledními dvěma koly)
```

Odečet vyšší o víc než 100 m³ než předchozí integrace odmítne: skoro jistě chybí desetinná
čárka nebo přebývá nula. Velký pokles projde, to je výměna vodoměru.

**Pozor na kolečka číselníku:** poslední kubíkové kolečko se přetáčí už ve chvíli, kdy ručička
×0,1 jde přes 9. Když je ručička ×0,1 na 9 a kolečko napůl nebo už na novém čísle, platí nižší
kubík (např. kolečko 4474, ručičky 925 → `4473,925`).

Kladná ztráta znamená, že vodoměry pod ním naměřily méně (únik, podměřování starých vodoměrů,
odběr bez vodoměru). Do výpočtu jdou jen kola, ve kterých mají odečet všechny vodoměry skupiny.
Když stav některého klesne (výměna vodoměru), období se přeskočí.

| Atribut | Význam |
|---|---|
| `od`, `do` | kola, mezi kterými se počítalo |
| `cas_porovnani` | čas kola, ke kterému se nadřazený a podružné porovnávají („9. 12. 11:43“) |
| `procent` | ztráta v % z přírůstku nadřazeného vodoměru |
| `hlavni_l` (= `nadrazeny_l`), `podruzne_l` | přírůstek nadřazeného a součet podružných |
| `interpolovano`, `interpolovano_z` | stav hlavního v kole je odhad mezi dvěma body portálu (čas a stav obou) |
| `cas_odectu`, `nadrazeny_stav_l` | čas posledního kola a stav nadřazeného v tu chvíli (u hlavního z portálu odhad, rozsah v `nadrazeny_stav_rozsah_l`) |
| `nadmerek_l` | jen při záporné ztrátě: o kolik podružné naměřily víc (kladně) |
| `rozsah_l` | nejmenší a největší možná ztráta (jen hlavní vodoměr z portálu) |
| `ceka_na_portal` | novější kolo čeká, až portál zveřejní data za jeho čas |

Vedle ztráty má každý nadřazený vodoměr senzor **Stav při posledním odečtu podružných**: stav v čase
posledního kola (u hlavního z portálu odhad, rozsah v atributu `rozsah_l`), v jednotce
odečtů, pro nákres vedle odečtů podružných ze stejné chvíle.
| `celkem_l`, `celkem_procent`, `celkem_od` | součet všech období |
| `obdobi` | posledních 10 období (`od`, `do`, `ztrata_l`, `procent`) |
| `podruzne` | názvy vodoměrů pod ním |

**Proti koncovým vodoměrům:** vodoměr, pod kterým jsou další společné vodoměry (typicky hlavní
→ společné → byty), má navíc senzory **Ztráta proti koncovým vodoměrům** a **Ztráta proti
koncovým – fakturační období**. Porovnávají ho rovnou se součtem vodoměrů na konci stromu
(bytů), bez společných mezi nimi. Když byty s hlavním sedí a ztráta je jen proti společným,
podměřují společné vodoměry (bývají předimenzované na slabé průtoky); když chybí i proti
bytům, voda opravdu teče jinudy. Atributy jsou stejné jako u ztráty, `podruzne` jsou názvy
koncových vodoměrů a u fakturačního období `od_text` říká, odkdy se porovnává. Bytům bez
stavu na začátku období se chybějící úsek dopočítá ze společného vodoměru nad nimi (když
chybí víc bytům pod jedním společným, dopočte se jejich součet); jen když to nejde, porovnává
se od prvního kola, kde mají odečet všechny byty.

**Nerozúčtováno:** spotřeba hlavního vodoměru za období má s cenou navíc atributy
`nerozuctovano_l`, `nerozuctovano_kc` a `nerozuctovano` (text): kolik z hlavního zatím není
v cenách bytů (koncových vodoměrů). Je v tom voda po posledním odečtu bytů, úsek bytů bez
odečtu na začátku období, dorovnání na celé m³ a ztráty.

#### Hlavní vodoměr: portál, nebo ručně

Ztráty se vždy porovnávají **ve stejném čase**: v kole odečtů podružných. Když v kole zadáš
i ruční odečet hlavního vodoměru (fotka číselníku), použije se ten a ztráta je přesná. Jinak
se stav hlavního v čase kola odhadne z portálu: portál dává spotřebu po šesti hodinách a se
zpožděním 8–25 h, takže se ztráta dopočítá, až data zveřejní (do té doby `ceka_na_portal`),
a je to odhad s rozsahem `rozsah_l` (`interpolovano: true`). Ztráty ve větvích (společný proti
bytům) jsou přesné hned.

Volba **Stav hlavního vodoměru pro výpočty** určuje, z čeho se počítá spotřeba za fakturační
období a Kč. V obou režimech jde zapsat ruční odečet hlavního vodoměru a novější ruční odečet má vždy
přednost. Rozdíl je jen v datech z portálu:

- **Portál automaticky** (výchozí): poslední data z portálu, nebo ruční odečet,
  když je novější. Ten stav ukazuje i *Stav pro výpočty*. Tlačítko *Nahrát data z portálu*
  je vypnuté (není co nahrávat).
- **Jen ruční odečty:** jen ruční odečty hlavního vodoměru a stav převzatý
  tlačítkem **Nahrát data z portálu** (číselník a čas posledního odečtu na portálu). Bez
  stisku se data z portálu do výpočtů nedostanou, *Aktualizovat* je jen stáhne. Platí
  novější z obou; ruční odečet stejně starý nebo novější převzetí odmítne. Tlačítko má
  plnou ikonu a atribut `popis` „nová data k nahrání“, když má portál novější stav.

### Fakturační období

V nastavení integrace zadáš **začátek fakturačního období** (datum odečtu z poslední faktury),
jak často VHS fakturuje (měsíčně, čtvrtletně, pololetně, ročně) a volitelně **cenu vody**
(vodné + stočné za m³ s DPH). Další období se dopočítají sama. Pak přibudou senzory:

| Senzor | Kde | Co ukazuje |
|---|---|---|
| **Spotřeba – fakturační období** | každý vodoměr | spotřeba od začátku období (l) |
| **Ztráta – fakturační období** | vodoměr s podružnými | součet ztrát od začátku období (l) |

Atributy: `obdobi_od`, `obdobi_do` (poslední den období), `od` a `do` (odkdy a dokdy jsou data),
`presny_zacatek`, `cena_kc` (a `cena` jako text „1 250 Kč“), `odhad_l`, `odhad_kc` a `odhad_cena` (odhad za celé období podle dosavadního
tempa, od tří dnů dat); u ztráty i `cas_porovnani`, `hlavni_l`, `podruzne_l`, `procent`,
`nadmerek_l` a `interpolovano`.

Stav na začátku období se dopočítá z odečtů kolem něj (lineárně), u hlavního vodoměru
z portálu je přesný (půlnoc je hranice šestihodinového úseku). Když před začátkem žádný odečet
není, počítá se od prvního odečtu v období (`presny_zacatek: false`). Když takový kus chybí
jen jednomu podružnému ve skupině (třeba po výměně vodoměru), dopočítá se mu ze společného:
přírůstek společného minus ostatní podružné za ten úsek (`dopocteno_l`). Součet podružných
a ztráty pak sedí se společným vodoměrem. Když jsou spotřeby nadřazeného i všech jeho
podružných známé od začátku období, ztráta je přesně jejich rozdíl k času posledního kola, ve
kterém mají hodnotu všichni ve skupině (`cas_porovnani`); jinak je to součet ztrát mezi koly
odečtů. Novější stav jen hlavního vodoměru (portál, ruční odečet bez podružných) tak ztrátu
nezkreslí.

VHS fakturuje rozdíl celých m³ a nevyfakturovaný zlomek přechází do dalšího období. Hlavní
vodoměr proto počítá za období stejně: od stavu na začátku období zaokrouhleného dolů na celé
m³ (1 229,6 → 1 229). Voda od celého m³ do začátku období (atribut `pred_zacatkem_l`) protekla
před začátkem období, takže do ztráty nepatří; senzor ztráty ji ukáže jen pro informaci
v atributu `posunuty_zacatek_l`. VHS fakturuje podle
svého odečtu, který nemusí být přesně o půlnoci zadaného dne, takže proti faktuře může být
malý rozdíl.

### Schéma vodoměrů na dashboard

![Schéma vodoměrů – náhled s vymyšlenými čísly](docs/dashboard/nahled.svg)

Ukázka pro dům s hlavním vodoměrem, dvěma společnými a čtyřmi byty: [`docs/dashboard/schema.svg`](docs/dashboard/schema.svg)
(obrázek) a [`docs/dashboard/karta.yaml`](docs/dashboard/karta.yaml) (karta *Picture elements*).
Obrázek zkopíruj do `/config/www/voda/schema.svg`, kartu vlož přes *Upravit dashboard → Přidat
kartu → Ruční* a v ní nahraď ID entit svými (`12345_xx_0000001` je číslo měřidla, `byt_1` atd.
názvy podružných vodoměrů). Jiné názvy bytů přepíšeš přímo v textech SVG.

## Zpoždění dat

Portál zveřejňuje data **se zpožděním řádově hodin až půl dne**: odečet z 5:42 byl na portálu
vidět až večer. Podle sledování jednoho měřidla se čte dvakrát denně (v 5:42 a 17:42), na portálu
je vidět za 8 až 13 hodin a poslední úplný den bývá hotový až odpoledne až večer následujícího
dne. Nová data přibývají po dávkách, ne průběžně.

**Jak často se stahuje:** integrace se **každou hodinu** podívá jen na úvodní stránku portálu
(jeden požadavek) a zjistí, jestli je tam nový odečet. Až když se změní, stáhne všechna data
(pět stránek), takže data máš v Home Assistantu do hodiny po zveřejnění na portálu. Pro jistotu
se celé stažení udělá nejméně jednou denně i bez změny, a kdykoli tlačítkem *Aktualizovat*.
Interval se proto nenastavuje. *Poslední kontrola portálu* je čas posledního kontaktu s
portálem, kdy se naposled stáhla všechna data je v atributu `posledni_stazeni_dat`.

**Chyby přihlášení:** Portál občas krátkodobě odmítne přihlášení, i když je heslo správné (v
měření se to opakovalo denně ve stejných hodinách a další pokus za pár minut prošel). Integrace
proto o nové heslo požádá až po třech odmítnutích po sobě; jednotlivá odmítnutí jen zapíše do logu
jako varování. Hláška „Příliš mnoho přesměrování“ je brána jako dočasná chyba, ne jako špatné
heslo. Pokud se současně přihlašuješ k portálu i jiným nástrojem (např. `tools/watch_updates.py`)
pod stejným účtem, mohou se relace navzájem vyhazovat; dá se to jen předpokládat, z kódu to
ověřit nejde.

*Aktuální stav vodoměru* proto může být o toto zpoždění pozadu za skutečným
vodoměrem; kdy byl stav odečten, říká *Poslední odečet*. Navíc se zveřejňují jen dokončené
šestihodinové kroky, proto integrace ukazuje **poslední úplný den** místo „dnes" a „včera".
Časy si můžeš sledovat sám přes `tools/watch_updates.py`; jde o měření u jednoho měřidla a u jiného
se mohou lišit.

**Proč vlastní statistika:** statistiku senzoru stavu počítá Home Assistant ze změn jeho hodnoty,
takže spotřebu zapíše do hodiny, kdy se hodnota na portálu objevila, a ne kdy voda tekla (denní
sloupce jsou posunuté asi o půl dne). Proto integrace zapisuje i **vlastní statistiku spotřeby**,
která každou hodinu zařadí tam, kam patří (viz níže).

## Historie spotřeby

Integrace vede **vlastní statistiku spotřeby** `vhs_benesov:<měřidlo>_consumption` („Spotřeba vody
(VHS Benešov)“, v m³). Hodinové řádky se skládají ze stavu měřidla po dnech a spotřeby po
šesti hodinách tak, aby každá spotřeba skončila v hodině, do které patří.

- **První naplnění:** Při přidání s volbou **Stáhnout historická data** se na pozadí projdou
  všechny měsíce, které portál nabízí (od května 2022). Trvá to asi 3–4 minuty: požadavky jdou
  jeden po druhém s pauzou kolem 1,5 s a při odpovědi 429 nebo 503 klient počká a zkusí to znovu.
  Stejné naplnění proběhne samo po aktualizaci ze starší verze, která historii zapisovala do
  statistiky senzoru.
- **Průběžně:** Po každé změně dat na portálu se přepočítají poslední dny a zapíšou znovu. Počítají
  se jen dokončené šestihodinové kroky, neúplný poslední den se nenatahuje na stav odečtu a po
  zveřejnění zbytku se správně dopíše. Opakované zapsání týchž dat nic nezmění. Na přelomu měsíce
  se předchozí měsíc dotáhne z portálu jen jednou, dokud nejsou jeho poslední kroky úplné.
- **Průběh** je vidět v upozornění (zvoneček) a ve **Stavu historie**: `stahuje se z portálu
  (38/53 měsíců)`, `zapisuje se do statistik`, nakonec `hotovo`, nebo `chyba`. Kdy celé stažení naposled
  doběhlo, ukazuje atribut `dokonceno`. Atributy: `statistika` (její ID), `zapsano_do`
  (poslední zapsaná hodina), `dokonceno`, `od`, `do`, `zaznamu`. Stav zůstane i po restartu.
- Nejjemnější data portálu jsou po **6 hodinách**. Hodinové statistiky se dopočítají, takže
  **den, týden, měsíc i rok jsou přesné**, jen rozlišení v rámci šesti hodin je odhad.
- **Statistika senzoru stavu** (`sensor.<měřidlo>_aktualni_stav_vodomeru`) už Home Assistant nevede
  (senzor nemá `state_class`). Pokud jsi integraci používal už před touto změnou, HA ti ve Vývojářských
  nástrojích → Statistiky nabídne **opravit** upozornění „statistika se už nezapisuje“ a starou
  statistiku smazat; je posunutá o hodiny až půl dne, proto ji smaž a v grafech i Energy
  dashboardu používej statistiku spotřeby.
- **Ochrana portálu:** celý import je zátěž (řádově stovka požadavků), proto se nespustí znovu,
  dokud běží předchozí, a další je možný až **za den** po úspěšném (po chybě za čtvrt hodiny).
  Platí i pro tlačítko a restarty Home Assistantu. Když je import odmítnutý, ukáže to
  upozornění s časem, kdy bude možný; automatické naplnění po aktualizaci jen počká.
- Po odstranění integrace statistika v databázi zůstane; smazat ji jde ve Vývojářských nástrojích
  → Statistiky.

## Energy dashboard a grafy

**Energy dashboard:** *Nastavení → Dashboardy → Energie → Přidat zdroj vody* a vyber
**Spotřeba vody (VHS Benešov)** (statistika `vhs_benesov:<měřidlo>_consumption`). Díky historii
uvidíš spotřebu i za dobu před instalací a každou hodinu ve správném dni.

`<měřidlo>` v příkladech nahraď číslem svého měřidla zapsaným jako ID (např. `12345-XX-0000001`
→ `12345_xx_0000001`). ID entit vznikají z názvů při prvním přidání a **v jazyce Home Assistantu**,
proto si je zkontroluj ve Vývojářských nástrojích → Stavy (filtr podle čísla měřidla). ID statistiky
uvidíš ve Vývojářských nástrojích → Statistiky nebo v atributu `statistika` u *Stav historie*.

**Karta přehledu:**

```yaml
type: entities
title: Voda
entities:
  - entity: sensor.<měřidlo>_aktualni_stav_vodomeru
    name: Stav vodoměru
  - entity: sensor.<měřidlo>_posledni_odecet
    name: Poslední odečet
  - type: divider
  - entity: sensor.<měřidlo>_den_spotreby
    name: Data za den
  - entity: sensor.<měřidlo>_spotreba_posledni_uplny_den
    name: Spotřeba
  - entity: sensor.<měřidlo>_spotreba_tento_tyden
    name: Tento týden
  - entity: sensor.<měřidlo>_spotreba_v_tomto_mesici
    name: Tento měsíc
  - entity: button.<měřidlo>_aktualizovat
    name: Aktualizovat
```

**Vývoj v čase a srovnání měsíců:** sloupce po měsících od roku 2022, stejné měsíce různých
let jsou vedle sebe (např. září 2025 a září 2026). Pro denní sloupce za 30 dní dej
`period: day` a `days_to_show: 30`.

```yaml
type: statistics-graph
title: Spotřeba po měsících
entities:
  - vhs_benesov:<měřidlo>_consumption
stat_types:
  - change
chart_type: bar
period: month
days_to_show: 730
```

V Energy dashboardu vyber měsíc a zapni **Porovnat**: srovnává se s **předchozím obdobím
stejné délky**, tedy s předchozím měsícem, ne se stejným měsícem loni. Nejstarší měsíc
(5/2022) je neúplný, data začínají 4. 5. 2022.

**Letos proti loňsku po dnech:** základní karty Home Assistantu nedovedou zobrazit stejné období
o rok dřív, proto je potřeba karta
[ApexCharts Card](https://github.com/RomRider/apexcharts-card) z Marketplace (dříve HACS),
po stažení obnov stránku. Řada *Loni* se posune o 365 dní a leží přes letošní. Popisek s hodnotami
je nad grafem (datum a pod sebou Letos a Loni s barevnými kolečky); k úpravě rámečku slouží
[card-mod](https://github.com/thomasloven/lovelace-card-mod), bez něj karta funguje, jen bude
popisek širší.

Statistika spotřeby je externí, nemá žádnou entitu, a ApexCharts jinak chce entitu. Proto se
data čtou přes `data_generator` přímo z rekordéru a jako `entity` stačí dosadit libovolný
existující senzor integrace (slouží jen kartě; hodnoty se berou ze statistiky, v litrech).

```yaml
type: custom:apexcharts-card
card_mod:
  style: |
    .apexcharts-xaxistooltip-text { min-width: 0 !important; }
    .apexcharts-xaxistooltip { width: auto !important; }
    .apexcharts-xaxistooltip:before,
    .apexcharts-xaxistooltip:after {
      bottom: auto !important;
      top: 100% !important;
      border-bottom-color: transparent !important;
    }
    .apexcharts-xaxistooltip:before { border-top-color: #90a4ae !important; }
    .apexcharts-xaxistooltip:after { border-top-color: #1c1c1c !important; }
    .apexcharts-tooltip { display: none !important; }
header:
  show: true
  title: Spotřeba po dnech (poslední 2 měsíce vs. loni)
graph_span: 60d
span:
  end: day
chart_type: line
apex_config:
  chart:
    height: 320
  grid:
    padding:
      top: 95
  legend:
    fontSize: 12px
  tooltip:
    enabled: true
    custom: |
      EVAL:function() { return ''; }
  xaxis:
    tooltip:
      enabled: true
      offsetY: -240
      formatter: |
        EVAL:function(val, opts) {
          try {
            const w = opts.w;
            const i = opts.dataPointIndex;
            const f = (x) => (x == null ? '-' : Math.round(x).toLocaleString('cs-CZ') + ' L');
            const d = new Date(Number(val)).toLocaleDateString('cs-CZ');
            return '<div style="text-align:left;line-height:1.6;white-space:nowrap">'
              + d + '<br>'
              + '<font color="#4fc3f7">&#9679;</font> Letos: <b>' + f(w.globals.series[0][i]) + '</b><br>'
              + '<font color="#ff9800">&#9679;</font> Loni: <b>' + f(w.globals.series[1][i]) + '</b>'
              + '</div>';
          } catch (e) {
            return val;
          }
        }
series:
  - entity: sensor.<měřidlo>_aktualni_stav_vodomeru
    name: Letos
    unit: L
    type: area
    color: "#4fc3f7"
    stroke_width: 2
    opacity: 0.45
    curve: smooth
    data_generator: |
      const id = 'vhs_benesov:<měřidlo>_consumption';
      const res = await hass.callWS({
        type: 'recorder/statistics_during_period',
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        statistic_ids: [id],
        period: 'day',
        types: ['change'],
      });
      return (res[id] || []).map((i) => [i.start, (i.change || 0) * 1000]);
    group_by:
      func: last
      duration: 1d
  - entity: sensor.<měřidlo>_aktualni_stav_vodomeru
    name: Loni
    unit: L
    type: line
    color: "#ff9800"
    stroke_width: 2
    stroke_dash: 3
    curve: smooth
    offset: -365d
    data_generator: |
      const id = 'vhs_benesov:<měřidlo>_consumption';
      const res = await hass.callWS({
        type: 'recorder/statistics_during_period',
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        statistic_ids: [id],
        period: 'day',
        types: ['change'],
      });
      return (res[id] || []).map((i) => [i.start, (i.change || 0) * 1000]);
    group_by:
      func: last
      duration: 1d
```

Loňská data tam jsou jen po stažení historie. Poslední den bývá neúplný (portál data doplňuje se
zpožděním), proto čára na konci krátce klesne; po dopočtu portálu se to srovná.

## Automatizace

Upozornění na neobvykle velkou denní spotřebu (například prasklá hadice). Spustí se až po
odečtu, který den dokončí, protože portál zná spotřebu se zpožděním:

```yaml
automation:
  - alias: Velká spotřeba vody
    triggers:
      - trigger: numeric_state
        entity_id: sensor.<měřidlo>_spotreba_posledni_uplny_den
        above: 1500
    actions:
      - action: notify.mobile_app
        data:
          message: >-
            Spotřeba vody za
            {{ state_attr('sensor.<měřidlo>_spotreba_posledni_uplny_den', 'den') }}
            byla {{ states('sensor.<měřidlo>_spotreba_posledni_uplny_den') }} l.
```

`numeric_state` se spustí jednou při překročení hranice, ne při každém stažení. Hranici uprav
podle své spotřeby.

Upozornění, když vodoměr dlouho neposlal data (práh 36 hodin, protože portál zveřejňuje
data se zpožděním):

```yaml
automation:
  - alias: Vodoměr mlčí
    triggers:
      - trigger: template
        value_template: >-
          {{ now() - states('sensor.<měřidlo>_posledni_odecet') | as_datetime > timedelta(hours=36) }}
    actions:
      - action: notify.mobile_app
        data:
          message: Vodoměr neposlal data už přes 36 hodin.
```

## Jak to funguje

Portál je ASP.NET WebForms aplikace bez API. Klient se přihlásí formulářem `Login.aspx`
(`__VIEWSTATE`, `__EVENTVALIDATION`), autentizační cookie `SE_Pilote_Cookie` drží sám, protože
ji `aiohttp` CookieJar odmítá, a po vypršení session se přihlásí znovu a původní požadavek
zopakuje. Data jsou vložená v HTML jako pole grafů jqPlot (`Site_Energie.aspx?Affichage=…`):

| Údaj | Stránka | Jednotka |
|---|---|---|
| Denní spotřeba | `ConsoJour` | litry |
| Měsíční spotřeba | `ConsoMois` | m³ |
| Stav měřidla na konci dne | `IndexJour` | m³ |
| Spotřeba po 6 hodinách | `CourbeMois` | litry |

Starší měsíce jdou načíst parametry `Annee` a `Mois`. Stav vodoměru se čte z číselníku na
hlavní stránce. Alarmy z portálu (netěsnost, nadměrná spotřeba) integrace zatím nečte.

## Vývoj

```bash
python3 -m venv .venv && .venv/bin/pip install aiohttp -r requirements-test.txt
.venv/bin/python -m pytest
```

Testy ověřují parsery na markupu ze skutečného portálu (osobní údaje nahrazené), klienta proti
falešnému portálu včetně vypršení session a integraci proti skutečnému jádru Home Assistantu.

Nástroje pro ověření proti živému portálu (údaje jen z proměnných prostředí, do repa se
neukládají):

```bash
export VHS_LOGIN='…' VHS_PASSWORD='…'
.venv/bin/python tools/live_check.py --dump   # stránky uloží do tools/*.local.html
.venv/bin/python tools/live_history.py        # zkouška stažení celé historie
.venv/bin/python tools/diagnose_login.py      # diagnostika přihlášení
.venv/bin/python tools/analyze_night.py       # rozbor noční spotřeby z celé historie
.venv/bin/python tools/compare_invoice.py 2026-05-22 817 2026-08-24 884  # stavy z faktury proti portálu
.venv/bin/python tools/watch_updates.py       # sleduje, kdy se na portálu objevují nová data
./tools/install_watch_cron.sh                 # totéž na pozadí přes cron (každých 10 minut)
```

Před zveřejněním změn pusť `./tools/kontrola-udaju.sh`.

## Přístup k datům

Data poskytuje portál dálkových odečtů Vodohospodářské společnosti Benešov. Integrace je
neoficiální, přihlašuje se uživatelskými údaji, čte běžné stránky portálu a nepoužívá žádné
neveřejné rozhraní. Běžná kontrola (každou hodinu) je jeden požadavek, celé stažení pět stránek jen při novém
odečtu, historie se stahuje s pauzami jen
na požádání.

Pokud si provozovatel nepřeje, aby integrace existovala, otevřete prosím
[issue](https://github.com/joazif/ha-vhs-benesov/issues), repozitář bude stažen.
