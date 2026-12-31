# Změny

## Nevydáno

- *Stav pro výpočty* hlavního vodoměru při volbě Portál automaticky ukazuje stav,
  ze kterého se opravdu počítá (poslední data z portálu, nebo novější ruční odečet), ne
  poslední uložený odečet.
- Tlačítko *Nahrát data z portálu* je při volbě Portál automaticky vypnuté a na
  stránce zařízení se neukazuje; při volbě Jen ruční odečty se zase zapne.
- Volby zdroje hlavního vodoměru přejmenované na *Portál automaticky* a *Jen ruční
  odečty*, popisek je kratší a po řádcích.

## 0.2.1

### Přidáno
- Náhled schématu vodoměrů s vymyšlenými čísly v README.
- Tlačítko **Nahrát data z portálu**: převezme poslední stav z portálu jako stav hlavního
  vodoměru pro výpočty. Volba zdroje hlavního vodoměru **Ručně a tlačítkem Nahrát data**
  bere do spotřeby za období a Kč jen ruční odečty a takhle převzatá data. Tlačítko ukáže,
  když má portál novější stav (ikona, atribut `popis`).
- Senzory **Ztráta proti koncovým vodoměrům** a **Ztráta proti koncovým – fakturační
  období** u vodoměru, pod kterým jsou společné vodoměry: hlavní proti součtu bytů.
  Bytům bez stavu na začátku období se chybějící úsek dopočte ze společného vodoměru,
  když chybí víc bytům pod jedním společným, dopočte se jejich součet.
- Atributy `nerozuctovano_l`, `nerozuctovano_kc` a `nerozuctovano` u spotřeby hlavního
  vodoměru za období: kolik z faktury zatím není v cenách bytů.
- Atributy ztrát `cas_porovnani`, `hlavni_l`, `interpolovano` a `interpolovano_z` (z jakých
  bodů portálu se stav hlavního odhadl), u senzorů stavu `cas_stavu`, `zdroj_text` a `popis`.

### Změněno
- **Ztráta za fakturační období** se počítá k času posledního kola, ve kterém mají hodnotu
  nadřazený i všechny jeho podružné. Dřív se hlavní vodoměr z novějších dat portálu porovnával
  se staršími odečty podružných a vycházela falešná ztráta.
- Voda od celého m³ do začátku období (`posunuty_zacatek_l`) se do ztráty nepočítá, zůstává
  jen jako informace; atribut `ztrata_v_obdobi_l` odpadl.
- Ve volbě **Ručně** se stav hlavního v kole bez jeho odečtu odhadne z portálu (označeně).
- *Ruční odečet – stav / čas* hlavního vodoměru se jmenují **Stav pro výpočty**, *Stav
  v posledním kole* **Stav při posledním odečtu podružných** (ID entit zůstávají).
- Přepsané české texty v nastavení, nápovědách, chybách a upozorněních (srozumitelnější,
  jednotné tykání).

## 0.2.0

### Přidáno
- Ukázkové **schéma vodoměrů** na dashboard: obrázek a karta v `docs/dashboard`.
- **Podružné vodoměry a ztráty.** Vodoměry v domě za hlavním vodoměrem se přidávají jako
  podúrovně integrace (*Přidat podružný vodoměr*), i jako strom: hlavní → společný → byty.
  Každý vodoměr má senzory **Stav vodoměru** (l) a **Čas posledního odečtu**, políčka
  **Nový odečet**, **Datum odečtu** a **Čas odečtu** (pro zpětný odečet, např. z fotky) a tlačítko **Zapsat
  odečet**. Odečty se zadávají v litrech ručně, akcí `vhs_benesov.record_reading` (API,
  automatizace, i se zpětným časem odečtu), nebo se berou z jiné entity s posunem (např. ESP).
- **Stav vodoměru** má dlouhodobou statistiku podle času odečtu, takže zpětné odečty jsou
  v grafu historie na správném místě.
- Senzor **Ztráta** u každého vodoměru, pod kterým jsou další: kolik vody chybí mezi posledními
  dvěma koly odečtů, v litrech a v %, s historií posledních období. Atributy `cas_odectu`
  a `nadrazeny_stav_l` ukazují stav nadřazeného vodoměru v čase posledního kola, `nadmerek_l`
  o kolik podružné naměřily víc, když je ztráta záporná.
  Tlačítko **Aktualizovat** ztráty také přepočítá. Senzor **Stav v posledním kole** ukazuje
  stav nadřazeného vodoměru v čase posledního kola.
- Volba **Jednotka odečtů**: odečty se zadávají v litrech, nebo v m³ jako na číselníku
  (`4473,925`). Odečet o víc než 100 m³ vyšší než předchozí se odmítne (chybějící čárka).
- **Fakturační období** v nastavení: začátek (datum odečtu z faktury), délka (měsíčně až
  ročně) a volitelně cena vody za m³. Každý vodoměr má senzor **Spotřeba – fakturační
  období** (s odhadem za celé období a částkou v Kč), vodoměry s podružnými i **Ztrátu –
  fakturační období**. Podružnému, kterému chybí začátek období (výměna vodoměru), se
  chybějící kus dopočítá ze společného vodoměru, aby součet seděl. Ztráta je rozdíl
  spotřeb nadřazeného a podružných a hlavní vodoměr končí novějším ručním odečtem, takže
  čísla za období do sebe zapadají. Hlavní vodoměr počítá za období jako
  faktura VHS, od celého m³.
- Hlavní vodoměr bere stav pro bilanci z portálu (dopočítá se po zveřejnění dat, s rozsahem),
  nebo jen z ručních odečtů; volba v nastavení. Ruční odečet v kole má přednost vždy.

### Změněno
- Přehlednější senzory. Názvy spotřeb mají jednotný tvar a řadí se den, týden, měsíc:
  **Spotřeba – poslední den / tento týden / v tomto měsíci**.
- **Proti loňsku – poslední měsíce** se jmenuje podle nastavení, např. **Proti loňsku – 3 měsíce**.
  Nové atributy `zmena_procent`, `zmena_litry`, `spotreba_m3` a `loni_m3`.
- Diagnostika: datum se jmenuje **Poslední den** a části dne **Poslední den 00–06 h** atd., takže
  je vidět, ke kterému dni patří, a řadí se pod sebe.
- **Stav historie** ukazuje jen `hotovo`. Čas posledního celého stažení je v atributu
  `dokonceno` (staré datum v textu vypadalo, jako by se statistika nedoplňovala).
- ID entit se nemění.

### Odstraněno
- Senzory **Změna oproti loňsku v % / v objemu / za období**. Opakovaly senzor Proti loňsku,
  jejich hodnoty jsou teď v jeho atributech. Z registru se po aktualizaci smažou; pokud je
  máš na dashboardu nebo v automatizaci, nahraď je atributy senzoru Proti loňsku.

## 0.1.9

### Změněno
- README: tlačítka instalace jsou přímo u kroků, které dělají.

## 0.1.8

### Změněno
- README: instalace přes Marketplace (HACS vestavěný v Home Assistantu od 2026.11), pro starší
  verze HACS. Postup přes vlastní repozitář je pryč – integrace je v katalogu.

## 0.1.7

### Změněno
- Srovnání s loňskem je přehlednější. Mezi Senzory zůstaly dvě věty vedle sebe: **Proti loňsku –
  poslední měsíce** (dřív *Srovnání s loňskem*) a **Proti loňsku – tento měsíc** (dřív *Tento
  měsíc proti loňsku*). Číselné *Změna oproti loňsku v % / v objemu / za období* se přesunuly do
  Diagnostiky, kde dál slouží grafům a automatizacím. ID entit se nemění.

### Opraveno
- *Proti loňsku – tento měsíc* měl ikonu, která v Home Assistantu neexistuje; teď má
  `mdi:calendar-month`.

## 0.1.6

### Přidáno
- Senzor **Tento měsíc proti loňsku**: spotřeba od začátku měsíce do posledního úplného dne
  proti týmž dnům loni, jednou větou (`o 15 % méně (−1 840 l)`). Na rozdíl od srovnání celých
  měsíců se mění každý den. Počítá se ze statistiky spotřeby (žádné dotazy na portál navíc);
  atributy `obdobi`, `spotreba_m3`, `loni_m3`, `zmena_procent`.

## 0.1.5

### Přidáno
- Senzor **Srovnání s loňskem**: totéž co oba senzory změny jednou větou se znaménkem, např.
  `o 42 % víc (+19 535 l)` nebo `o 12 % méně (−4 210 l)`. Objem je v jednotce z nastavení
  (litry nebo m³), období srovnání je v atributu `obdobi`.

## 0.1.4

### Změněno
- *Změna oproti loňsku za období* je kratší a čte se v pořadí loni → letos, s dvoumístným
  rokem: `7–9/25 vs 7–9/26` (dřív `7–9/2026 vs 7–9/2025`), aby se vešla do řádku karty.

### Opraveno
- Z uloženého nastavení starších instalací se jednorázově smaže zrušená volba intervalu
  stahování (`scan_interval_hours`); integrace ji od 0.1.0 nepoužívá.

## 0.1.3

### Opraveno
- ID statistiky spotřeby se po prvním určení uloží a nemění se, i kdyby portál jednou nevrátil
  číslo měřidla (dřív by se zapisovalo do druhé statistiky a součty by se rozdvojily). Bez čísla
  měřidla se statistika zatím nezapisuje.
- Import celé historie a doplňování statistiky se nemohou překrývat (mají společný zámek).
- Když se úvodní stránka portálu nedá přečíst (změna webu), celé stažení se dělá nejvýš jednou za
  6 hodin, ne při každé hodinové kontrole.
- Nesmyslné datum nebo čas na stránce portálu už neshodí načtení dat.

### Změněno
- README: instalace začíná vyhledáním v HACS (integrace je v seznamu HACS), přidání vlastního
  repozitáře zůstává jako záložní postup.

## 0.1.2

### Přidáno
- Atributy `zverejneno` a `zpozdeni_hodin` u senzoru *Poslední odečet*: kdy integrace nový odečet
  poprvé uviděla a o kolik hodin později, než byl odečten (zpoždění portálu).

### Opraveno
- README: příklad karty ApexCharts s grafem letos proti loňsku čte statistiku spotřeby přes
  `data_generator`; ApexCharts jinak vyžaduje entitu, kterou externí statistika nemá. Řady mají
  `group_by`, bez něj tooltip nespáruje hodnotu „Loni“ s letošním bodem. Popisek s hodnotami je
  nad grafem (datum, Letos a Loni s barevnými kolečky), upravený přes card-mod.
- README: popis občasného odmítnutí přihlášení portálem. Testy hlídají, že „Příliš mnoho
  přesměrování“ je dočasná chyba (ne žádost o nové heslo), a že statistika správně zvládne víc
  dní najednou, přeskočený odečet a přechod na zimní čas.

## 0.1.1

### Přidáno
- **Vlastní statistika spotřeby** `vhs_benesov:<měřidlo>_consumption` („Spotřeba vody (VHS
  Benešov)“, m³, hodinové řádky se stavem a součtem). Spotřeba je zapsaná do hodiny, do které
  patří, a ne do hodiny, kdy portál zveřejnil číslo (statistika senzoru stavu je kvůli tomu
  posunutá o hodiny až půl dne). Funguje v grafech i v Energy dashboardu.
- **Průběžné doplňování:** po každé změně dat na portálu se přepočítají poslední dny a zapíšou
  znovu. Počítají se jen dokončené šestihodinové kroky, neúplný poslední den se po zveřejnění
  zbytku dopíše, opakované zapsání týchž dat nic nezmění a součet nikdy neklesne. Na přelomu
  měsíce se předchozí měsíc dotáhne z portálu jen jednou, dokud není úplný.
- *Stav historie* ukazuje datum a čas posledního doběhnutí (`hotovo (04.10.2026 09:12)`) a má
  atributy `statistika`, `zapsano_do` a `dokonceno`.

### Opraveno
- Na začátku měsíce, než portál zveřejní první odečet, už načtení dat nekončí chybou (senzory
  nezůstanou na hodiny nedostupné): stavy se vezmou z měsíce posledního odečtu.
- Automatické opakování neúspěšného importu historie je řidší (po 6 hodinách), ať se portál
  nezatěžuje, když nejede. Po startu platí čtvrt hodiny jako dřív.
- Minimální verze Home Assistantu je 2026.9 (verze, se kterou je integrace testovaná; dřív
  zbytečně slibovala 2024.6, které nemá rozhraní statistik, jež kód používá).

### Změněno
- *Aktuální stav vodoměru* už nemá `state_class: total_increasing`, takže Home Assistant k němu
  nevede vlastní (kvůli zpoždění portálu posunutou) statistiku. Existující posunutou statistiku
  nabídne HA smazat ve Vývojářských nástrojích → Statistiky.
- Import historie plní novou statistiku od nuly (bez kotvy a hranice živých dat). Statistika
  senzoru stavu se už nezapisuje.
- Při aktualizaci ze starší verze se nová statistika sama naplní celou historií z portálu
  (po uplynutí odpočinku importu, nejvýš jednou za den).
- README a příklady karet používají novou statistiku (v kartě ApexCharts s `transform` na litry).

## 0.1.0

První verze.

- **Senzory:** aktuální stav vodoměru pro Energy dashboard, poslední odečet, spotřeba
  za poslední úplný den, tento týden a tento měsíc, změna oproti loňsku v %, v objemu
  a za období (počet měsíců 1, 3 nebo 6 v nastavení).
- **Jednotky objemu:** litry (výchozí) nebo m³, při přidání integrace i později v nastavení.
- **Diagnostika:** spotřeba po částech dne (`00–06 h` až `18–24 h`), poslední kontrola
  portálu a stav importu historie.
- **Historie:** jednorázový import celé historie spotřeby do statistik, s ochranou portálu
  (znovu až za den), pomalejším stahováním a průběhem viditelným v HA.
- **Více měřidel:** služba se identifikuje číslem měřidla.
- **Tlačítka:** Aktualizovat (stáhne vše hned, nejvýš jednou za minutu) a Stáhnout historii.
- Přihlášení a nové přihlášení při změně hesla.
- **Stahování podle změny odečtu:** každou hodinu se zjistí na úvodní stránce portálu (jeden
  požadavek), jestli je nový odečet, a všechna data se stáhnou jen při změně (a aspoň jednou denně). Data jsou v Home Assistantu do hodiny po zveřejnění na portálu.
- Nástroje: ověření proti živému portálu, sledování aktualizací portálu na pozadí
  (`tools/watch_updates.py`), rozbor noční spotřeby.
