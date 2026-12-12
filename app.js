/* Регистар на службени возила - статична апликација за анализа.
 * Податоци: data.csv (копија од analiza-za-sluzbeni-vozila-tidy.csv)
 */
(() => {
  'use strict';

  const SITE_URL = 'https://sluzbeni-vozila.gocemitevski.com/';
  const PLATE_RE = /^[A-Z]{2}-\d{2,4}-[A-Z0-9]{2}$/;
  // Totals from the published workbook (CELOSNA TABELA / SUMIRANO), used only
  // to explain why the detailed register differs from the summary sheet.
  const SOURCE_STATS = { rows: 910, duplicates: 23, summaryVehicles: 464, summary247: 209 };

  function applySourceStats(stats) {
    if (!stats || typeof stats !== 'object') return;
    for (const key of Object.keys(SOURCE_STATS)) {
      const value = Number(stats[key]);
      if (Number.isFinite(value)) SOURCE_STATS[key] = value;
    }
  }
  const DKSK_STATUS_LABELS = {
    matched: 'Се совпаѓа со Регистарот на ДКСК',
    filled: 'Дополнето од Регистарот на ДКСК',
    plate_not_found: 'Не е пронајдено во Регистарот на ДКСК',
    no_plate: 'Без употреблива табличка',
    conflict: 'Различно од Регистарот на ДКСК',
    institution_mismatch: 'Несовпаѓање со Регистарот на ДКСК',
    ambiguous: 'Различни податоци во Регистарот на ДКСК',
    unmapped_make: 'Непрепозната марка во Регистарот на ДКСК',
  };
  const DKSK_GENERIC_NOTES = new Set([
    'Plate not found in DKSK registry',
    'No usable registration plate',
    'Existing data already complete and compatible',
    'DKSK institution is clearly unrelated',
  ]);
  const DKSK_NOTE_LABELS = {
    'Multiple conflicting DKSK values for this plate': 'Регистарот на ДКСК има повеќе различни податоци за оваа ознака.',
  };

  function dkskNoteText(note) {
    if (DKSK_NOTE_LABELS[note]) return DKSK_NOTE_LABELS[note];
    return String(note ?? '').replace(/^Unmapped DKSK make:\s*/i, 'Непрепозната марка во Регистарот на ДКСК: ');
  }
  const PLATE_LOOKALIKES = {
    А: 'A', В: 'B', Е: 'E', К: 'K', М: 'M', Н: 'H',
    О: 'O', Р: 'P', С: 'C', Т: 'T', У: 'Y', Х: 'X',
    Ѕ: 'S', Ј: 'J', І: 'I',
  };

  const state = {
    records: [],
    institutions: [],
    cars: [],
    drivers: [],
    brands: [],
    carMap: new Map(),
    institutionMap: new Map(),
    plates: [],
    namedDrivers: new Set(),
  };

  let searchQuery = '';
  let currentCarPlate = '';
  let currentView = '';
  let dialogReturnPath = '/';
  let searchReturnPath = '/';
  let previousPath = '/';
  let lastPath = '/';
  let focusAfterRoute = false;
  let datalistValues = new Set();

  const numberFmt = new Intl.NumberFormat('mk-MK');

  /* ---------- текст и HTML ---------- */

  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));

  const clean = (value) => String(value ?? '').replace(/\s+/g, ' ').trim();

  const SEARCH_TRANSLITERATION = {
    а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ж: 'z', з: 'z',
    ѕ: 'dz', и: 'i', ј: 'j', к: 'k', л: 'l', љ: 'l', м: 'm', н: 'n',
    њ: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', ќ: 'k', у: 'u',
    ф: 'f', х: 'h', ц: 'c', ч: 'c', џ: 'd', ш: 's', ѓ: 'g', й: 'j',
  };

  // Keys are searchFold(brand) values, not raw brand names.
  const BRAND_ALIASES = {
    audi: ['ауди'],
    benelli: ['бенели'],
    bmw: ['бмв'],
    cevrolet: ['шевролет'],
    citroen: ['цитроен'],
    dacia: ['дачија'],
    daewoo: ['даеву', 'деу'],
    daihatsu: ['даихацу'],
    fiat: ['фиат'],
    ford: ['форд'],
    hjundai: ['хјундаи'],
    honda: ['хонда'],
    jeep: ['џип'],
    kia: ['киа'],
    lada: ['лада'],
    lancia: ['ланчиа'],
    'land rover': ['ленд ровер'],
    mazda: ['мазда'],
    'mercedes benz': ['мерцедес', 'mercedes'],
    mitsubishi: ['мицубиши'],
    nissan: ['нисан'],
    opel: ['опел'],
    peugeot: ['пежо'],
    renault: ['рено'],
    seat: ['сеат'],
    skoda: ['шкода'],
    suzuki: ['сузуки'],
    tojota: ['тојота'],
    volkswagen: ['волксваген', 'фолксваген', 'фолцваген'],
    volvo: ['волво'],
    zastava: ['застава'],
    'alfa romeo': ['алфа ромео'],
  };

  function searchFold(value) {
    let text = String(value ?? '').toLocaleLowerCase('mk');
    text = text.replace(/dž|ǆ/g, 'd').replace(/đ/g, 'd');
    text = text.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    text = text
      .replace(/lj/g, 'l')
      .replace(/nj/g, 'n')
      .replace(/gj/g, 'g')
      .replace(/kj/g, 'k')
      .replace(/sh/g, 's')
      .replace(/ch/g, 'c')
      .replace(/zh/g, 'z')
      .replace(/y/g, 'j');
    text = text.replace(/[а-шѕјљњќџѓ]/g, (ch) => SEARCH_TRANSLITERATION[ch] || ch);
    return text.replace(/[-–—_/]+/g, ' ').replace(/\s+/g, ' ').trim();
  }

  function brandSearchText(brand) {
    const key = searchFold(brand);
    const aliases = BRAND_ALIASES[key] || [];
    return [key, ...aliases.map(searchFold)].join(' ');
  }
  const uniq = (values) => [...new Set(values.filter((v) => v !== '' && v != null))];

  function num(value) {
    if (value === '' || value == null) return '';
    const n = Number(value);
    return Number.isFinite(n) ? numberFmt.format(n) : String(value);
  }

  function plural(count, one, few, many) {
    const abs = Math.abs(Number(count)) % 100;
    const last = abs % 10;
    if (abs >= 11 && abs <= 14) return many;
    if (last === 1) return one;
    if (last >= 2 && last <= 4) return few;
    return many;
  }

  function countLabel(count, one, few, many) {
    return `${num(count)} ${plural(count, one, few, many)}`;
  }

  function namesFrom(user) {
    return clean(user).split(/\s*,\s*/).map((s) => s.trim()).filter(Boolean);
  }

  function valueOr(value, fallback = 'Не е евидентирано') {
    return value ? esc(value) : `<span class="muted">${esc(fallback)}</span>`;
  }

  function institutionSlug(name) {
    let hash = 2166136261;
    for (const byte of new TextEncoder().encode(String(name))) {
      hash ^= byte;
      hash = Math.imul(hash, 16777619) >>> 0;
    }
    return hash.toString(16).padStart(8, '0');
  }

  function institutionHref(name) {
    return `/institution/${institutionSlug(name)}`;
  }

  function resolveInstitutionName(ref) {
    if (state.institutionMap.has(ref)) return ref;
    const needle = String(ref || '').toLowerCase();
    return state.institutions.find((inst) => institutionSlug(inst.name) === needle)?.name || ref;
  }

  function plateButton(plate) {
    return `<a class="plate-link plate-mark" href="/car/${encodeURIComponent(plate)}" title="Отвори профил на возило ${esc(plate)}"><span class="plate-band" aria-hidden="true">NMK</span><span class="plate-text">${esc(plate)}</span></a>`;
  }

  function plateWithDksk(car) {
    return `<span class="plate-badge-pair">${plateButton(car.plate)}${dkskBadge(car)}</span>`;
  }

  function instButton(name) {
    return `<a class="text-link" href="${institutionHref(name)}" title="Отвори институција: ${esc(name)}">${esc(name)}</a>`;
  }

  function kpi(label, value, note = '') {
    return `<div class="kpi">
      <div class="kpi-label">${esc(label)}</div>
      <div class="kpi-value">${esc(num(value))}</div>
      ${note ? `<div class="kpi-note">${esc(note)}</div>` : ''}
    </div>`;
  }

  function heroStat(label, value, note = '') {
    return `<div class="hero-stat">
      <strong>${esc(num(value))}</strong>
      <span>${esc(label)}</span>
      ${note ? `<small>${esc(note)}</small>` : ''}
    </div>`;
  }

  function insightCard(href, label, value, note, options = {}) {
    const valueHtml = options.plate
      ? `<span class="plate-mark"><span class="plate-band" aria-hidden="true">NMK</span><span class="plate-text">${esc(value)}</span></span>`
      : esc(value);
    return `<a class="insight-card" href="${esc(href)}">
      <span class="insight-label">${esc(label)}</span>
      <strong class="insight-value">${valueHtml}</strong>
      <span class="insight-note">${esc(note)}</span>
    </a>`;
  }

  function coverageStat(value, label, note) {
    return `<div class="coverage-stat">
      <strong>${esc(num(value))}</strong>
      <span>${esc(label)}</span>
      <small>${esc(note)}</small>
    </div>`;
  }

  function capitalizeFirstLetter(text) {
    const value = String(text ?? '');
    const index = value.search(/\p{L}/u);
    if (index === -1) return value;
    return value.slice(0, index) + value[index].toLocaleUpperCase('mk') + value.slice(index + 1);
  }

  function badge(text, tone = 'info', title = '') {
    return `<span class="badge ${tone}"${title ? ` title="${esc(title)}"` : ''}>${esc(capitalizeFirstLetter(text))}</span>`;
  }

  function dkskBadge(car) {
    if (!car.dkskConflicts || !car.dkskConflicts.size) return '';
    return badge('ДКСК', 'warn', 'Регистарот на ДКСК има различен податок за оваа ознака.');
  }

  function dkskCheckHtml(car) {
    const checks = [...car.dkskChecks.values()];
    if (!checks.length) return '';
    return `<div class="dksk-checks">${checks.map(({ status, note }) => {
      const label = DKSK_STATUS_LABELS[status] || status;
      const showNote = note && !DKSK_GENERIC_NOTES.has(note);
      const tone = ['plate_not_found', 'ambiguous', 'unmapped_make'].includes(status) ? 'warn' : 'info';
      return `<div class="dksk-check">${badge(label, tone)}${showNote ? `<span class="muted">${esc(dkskNoteText(note))}</span>` : ''}</div>`;
    }).join('')}</div>`;
  }

  function renderFlags(flags) {
    if (!flags.length) return '<span class="muted">Нема</span>';
    return `<span class="badges">${flags.map((f) => badge(f.text, f.tone, f.title)).join('')}</span>`;
  }

  function chips(values) {
    const arr = uniq(values);
    if (!arr.length) return '<span class="muted">Не е евидентирано</span>';
    const chip = (v) => `<span class="chip" title="${esc(v)}">${esc(v)}</span>`;
    return `<span class="chips">${arr.map(chip).join('')}</span>`;
  }

  function listText(values, fallback = 'Не е евидентирано') {
    const arr = uniq(values);
    if (!arr.length) return `<span class="muted">${esc(fallback)}</span>`;
    const item = (v) => `<span title="${esc(v)}">${esc(v)}</span>`;
    return `<span>${arr.map(item).join(' · ')}</span>`;
  }

  function limitText(rec) {
    if (rec.limitValue) {
      return `${num(rec.limitValue)}${rec.limitUnit ? ` ${rec.limitUnit}` : ''}`;
    }
    return rec.limitRaw || '';
  }

  function hasLimit(rec) {
    return Boolean(rec.limitValue || rec.limitRaw || rec.limitUnit);
  }

  function is247(rec) {
    return rec.usageCategory === '24/7' || rec.usage.includes('24/7');
  }

  function isRedundantUsage(category, usage) {
    const normalize = (value) => String(value ?? '')
      .toLocaleLowerCase('mk')
      .replace(/\s+/g, ' ')
      .trim()
      .replace(/[.,;:]+$/, '');
    const c = normalize(category);
    const u = normalize(usage);
    if (!c || !u) return false;
    if (u === c) return true;
    return u.replace(/^за\s+/, '') === c;
  }

  function usageLabel(value) {
    const text = String(value ?? '');
    return /^\p{L}/u.test(text) ? capitalizeFirstLetter(text) : text;
  }

  function vehicleText(car) {
    const brands = uniq([...car.brands]);
    const models = uniq([...car.models]);
    const years = uniq([...car.years]);
    const brand = brands.length ? brands.join(' / ') : 'Марката не е евидентирана';
    const model = models.length ? ` ${models.join(' / ')}` : '';
    const year = years.length ? `година ${years.join(' / ')}` : 'годината не е евидентирана';
    return `${brand}${model} · ${year}`;
  }

  function vehicleComboText(brand, model, year) {
    const name = [brand, model].filter(Boolean).join(' ');
    if (name && year) return `${name} од ${year} година`;
    if (name) return `${name} · годината не е евидентирана`;
    if (year) return `Непознато возило од ${year} година`;
    return 'Марката не е евидентирана и годината не е евидентирана';
  }

  function vehicleNameHtml(car) {
    const name = [...car.brands][0];
    return name ? esc(name) : '<span class="muted">Непозната марка</span>';
  }

  function vehicleModelHtml(car) {
    return listText([...car.models], 'Не е евидентиран');
  }

  /* ---------- CSV ---------- */

  function parseCSV(text) {
    const source = text.replace(/^\uFEFF/, '');
    const rows = [];
    let row = [];
    let field = '';
    let inQuotes = false;

    for (let i = 0; i < source.length; i += 1) {
      const ch = source[i];
      if (inQuotes) {
        if (ch === '"') {
          if (source[i + 1] === '"') {
            field += '"';
            i += 1;
          } else {
            inQuotes = false;
          }
        } else {
          field += ch;
        }
      } else if (ch === '"') {
        inQuotes = true;
      } else if (ch === ',') {
        row.push(field);
        field = '';
      } else if (ch === '\n') {
        row.push(field);
        rows.push(row);
        row = [];
        field = '';
      } else if (ch !== '\r') {
        field += ch;
      }
    }

    if (field.length || row.length) {
      row.push(field);
      rows.push(row);
    }

    const headers = rows.shift().map((h) => h.trim());
    return rows
      .filter((cells) => cells.some((cell) => cell !== ''))
      .map((cells) => {
        const record = {};
        headers.forEach((header, index) => {
          record[header] = (cells[index] ?? '').trim();
        });
        return record;
      });
  }

  /* ---------- модел на податоци ---------- */

  function buildData(rawRows) {
    const records = rawRows.map((row, index) => {
      const plate = clean(row.plate);
      return {
        sourceRow: clean(row.source_row) || String(index + 2),
        subject: clean(row.subject) || '(Непозната институција)',
        brand: clean(row.brand),
        model: clean(row.model),
        year: clean(row.year),
        plate,
        user: clean(row.user),
        func: clean(row.function),
        usage: clean(row.usage),
        usageCategory: clean(row.usage_category),
        basis: capitalizeFirstLetter(clean(row.basis)),
        restrictions: clean(row.restrictions),
        limitRaw: clean(row.fuel_limit_raw),
        limitValue: clean(row.fuel_limit_value),
        limitUnit: clean(row.fuel_limit_unit),
        mileageLog: clean(row.mileage_log),
        travelOrder: clean(row.travel_order),
        approver: clean(row.approver),
        fuelSpend: clean(row.fuel_spend_raw),
        privateMonthly: clean(row.private_monthly_raw),
        dkskStatus: clean(row.dksk_status),
        dkskMake: clean(row.dksk_make),
        dkskBrand: clean(row.dksk_brand),
        dkskModel: clean(row.dksk_model),
        dkskYear: clean(row.dksk_year),
        dkskInstitution: clean(row.dksk_institution),
        dkskNote: clean(row.dksk_note),
        isRealPlate: PLATE_RE.test(plate),
        isAllVehicles: plate === 'сите возила',
        names: namesFrom(row.user),
      };
    });

    const institutionMap = new Map();
    const carMap = new Map();
    const driverMap = new Map();

    const makeInstitution = (name) => ({
      name,
      records: [],
      cars: new Set(),
      unassigned: [],
      names: new Set(),
      has247Cars: new Set(),
      unusedCars: new Set(),
      costCars: new Set(),
      sharedCars: new Set(),
      brandCounts: new Map(),
      modelCounts: new Map(),
      topBrand: '',
      topBrandCount: 0,
      topModel: '',
      topModelCount: 0,
      noBasis: 0,
      noUsage: 0,
    });

    const makeCar = (plate) => ({
      plate,
      records: [],
      institutions: new Set(),
      brands: new Set(),
      models: new Set(),
      years: new Set(),
      names: new Set(),
      usages: new Set(),
      has247: false,
      hasCost: false,
      unused: false,
      shared: false,
      noBasis: 0,
      noLimit: 0,
      noApprover: 0,
      dkskConflicts: new Map(),
      dkskChecks: new Map(),
    });

    for (const rec of records) {
      if (!institutionMap.has(rec.subject)) institutionMap.set(rec.subject, makeInstitution(rec.subject));
      const inst = institutionMap.get(rec.subject);
      inst.records.push(rec);
      rec.names.forEach((name) => inst.names.add(name));
      if (!rec.basis) inst.noBasis += 1;
      if (!rec.usage && !rec.usageCategory) inst.noUsage += 1;

      if (rec.isRealPlate) {
        if (!carMap.has(rec.plate)) carMap.set(rec.plate, makeCar(rec.plate));
        const car = carMap.get(rec.plate);
        car.records.push(rec);
        car.institutions.add(rec.subject);
        if (rec.brand) car.brands.add(rec.brand);
        if (rec.model) car.models.add(rec.model);
        if (rec.year) car.years.add(rec.year);
        rec.names.forEach((name) => car.names.add(name));
        if (rec.usageCategory) car.usages.add(rec.usageCategory);
        if (is247(rec)) car.has247 = true;
        if (!rec.basis) car.noBasis += 1;
        if (!hasLimit(rec)) car.noLimit += 1;
        if (!rec.approver) car.noApprover += 1;
        if (rec.dkskStatus === 'conflict' || rec.dkskStatus === 'institution_mismatch') {
          const key = [rec.dkskStatus, rec.dkskBrand, rec.dkskModel, rec.dkskYear, rec.dkskInstitution].join('|');
          car.dkskConflicts.set(key, {
            status: rec.dkskStatus,
            make: rec.dkskMake,
            brand: rec.dkskBrand,
            model: rec.dkskModel,
            year: rec.dkskYear,
            institution: rec.dkskInstitution,
          });
        }
        if (rec.dkskStatus && rec.dkskStatus !== 'conflict' && rec.dkskStatus !== 'institution_mismatch') {
          const key = [rec.dkskStatus, rec.dkskNote].join('|');
          car.dkskChecks.set(key, { status: rec.dkskStatus, note: rec.dkskNote });
        }

        inst.cars.add(rec.plate);
        if (is247(rec)) inst.has247Cars.add(rec.plate);
      } else {
        inst.unassigned.push(rec);
      }

      for (const name of rec.names) {
        const key = name.toLocaleLowerCase('mk');
        if (!driverMap.has(key)) {
          driverMap.set(key, {
            name,
            functions: new Set(),
            institutions: new Set(),
            plates: new Set(),
            records: 0,
          });
        }
        const driver = driverMap.get(key);
        if (rec.func) driver.functions.add(rec.func);
        driver.institutions.add(rec.subject);
        if (rec.isRealPlate) driver.plates.add(rec.plate);
        driver.records += 1;
      }
    }

    for (const car of carMap.values()) {
      car.hasCost = car.records.some((rec) => Boolean(rec.fuelSpend));
      car.unused = car.names.size === 0;
      car.shared = car.names.size > 1 || car.institutions.size > 1;
      for (const subject of car.institutions) {
        const inst = institutionMap.get(subject);
        if (!inst) continue;
        if (car.unused) inst.unusedCars.add(car.plate);
        if (car.hasCost) inst.costCars.add(car.plate);
        if (car.shared) inst.sharedCars.add(car.plate);
        for (const brand of car.brands) {
          if (!inst.brandCounts.has(brand)) inst.brandCounts.set(brand, new Set());
          inst.brandCounts.get(brand).add(car.plate);
        }
        for (const model of car.models) {
          if (!inst.modelCounts.has(model)) inst.modelCounts.set(model, new Set());
          inst.modelCounts.get(model).add(car.plate);
        }
      }
    }

    for (const inst of institutionMap.values()) {
      const sortedBrands = [...inst.brandCounts.entries()].sort(
        (a, b) => b[1].size - a[1].size || a[0].localeCompare(b[0], 'mk'),
      );
      if (sortedBrands[0]) {
        inst.topBrand = sortedBrands[0][0];
        inst.topBrandCount = sortedBrands[0][1].size;
      }
      const sortedModels = [...inst.modelCounts.entries()].sort(
        (a, b) => b[1].size - a[1].size || a[0].localeCompare(b[0], 'mk'),
      );
      if (sortedModels[0]) {
        inst.topModel = sortedModels[0][0];
        inst.topModelCount = sortedModels[0][1].size;
      }
    }

    const brandMap = new Map();
    for (const car of carMap.values()) {
      for (const brand of car.brands) {
        if (!brandMap.has(brand)) {
          brandMap.set(brand, {
            brand,
            cars: new Set(),
            records: 0,
            institutions: new Set(),
            models: new Set(),
            names: new Set(),
            costCars: new Set(),
            cars247: new Set(),
          });
        }
        const entry = brandMap.get(brand);
        entry.cars.add(car.plate);
        entry.records += car.records.length;
        for (const subject of car.institutions) entry.institutions.add(subject);
        for (const model of car.models) entry.models.add(model);
        for (const name of car.names) entry.names.add(name);
        if (car.hasCost) entry.costCars.add(car.plate);
        if (car.has247) entry.cars247.add(car.plate);
      }
    }

    const institutions = [...institutionMap.values()].sort(
      (a, b) => b.cars.size - a.cars.size || a.name.localeCompare(b.name, 'mk'),
    );
    const cars = [...carMap.values()].sort((a, b) => a.plate.localeCompare(b.plate));
    const drivers = [...driverMap.values()].sort((a, b) => a.name.localeCompare(b.name, 'mk'));
    const brands = [...brandMap.values()].sort(
      (a, b) => b.cars.size - a.cars.size || a.brand.localeCompare(b.brand, 'mk'),
    );
    const namedDrivers = new Set(records.flatMap((rec) => rec.names));

    state.records = records;
    state.institutions = institutions;
    state.cars = cars;
    state.drivers = drivers;
    state.brands = brands;
    state.carMap = carMap;
    state.institutionMap = institutionMap;
    state.plates = cars.map((car) => car.plate);
    state.namedDrivers = namedDrivers;
  }

  function brandBarsHtml(entries, limit = 15) {
    const top = entries.slice(0, limit);
    const max = top.length ? top[0].cars.size : 1;
    return top.length
      ? top.map((entry) => {
        const width = Math.max(2, Math.round((entry.cars.size / max) * 100));
        return `<a class="bar-row" href="/search?q=${encodeURIComponent(entry.brand)}" title="${esc(entry.brand)} · ${countLabel(entry.cars.size, 'возило', 'возила', 'возила')}">
          <span class="bar-label">${esc(entry.brand)}</span>
          <span class="bar-track"><span class="bar-fill" style="width:${width}%"></span></span>
          <span class="bar-value">${entry.cars.size}</span>
        </a>`;
      }).join('')
      : '<div class="empty">Нема евидентирани марки.</div>';
  }

  /* ---------- преглед ---------- */

  function renderOverview() {
    const totalRecords = state.records.length;
    const noPlate = state.records.filter((rec) => !rec.isRealPlate).length;
    const withPlate = totalRecords - noPlate;
    const withCars = state.institutions.filter((inst) => inst.cars.size > 0).length;
    const carsWithBrand = state.cars.filter((car) => car.brands.size > 0).length;
    const sharedCars = state.cars.filter((car) => car.shared).length;
    const unusedCars = state.cars.filter((car) => car.unused).length;
    const costCars = state.cars.filter((car) => car.hasCost).length;
    const largestFleet = state.institutions.find((inst) => inst.cars.size > 0);
    const mostSharedCar = [...state.cars].sort((a, b) => b.names.size - a.names.size)[0];
    const topBrand = state.brands[0];

    document.getElementById('overview-kpis').innerHTML = [
      heroStat(plural(state.institutions.length, 'Институција', 'Институции', 'Институции'), state.institutions.length, `${withCars} со возила`),
      heroStat(plural(state.cars.length, 'Возило', 'Возила', 'Возила'), state.cars.length, `${carsWithBrand} со марка`),
      heroStat(plural(totalRecords, 'Запис', 'Записи', 'Записи'), totalRecords, `${noPlate} без регистрација`),
      heroStat(plural(state.brands.length, 'Марка', 'Марки', 'Марки'), state.brands.length, plural(state.brands.length, 'различен производител', 'различни производители', 'различни производители')),
    ].join('');

    const insights = [];
    if (largestFleet) {
      insights.push(insightCard(
        institutionHref(largestFleet.name),
        'Најголем возен парк',
        largestFleet.name,
        countLabel(largestFleet.cars.size, 'возило', 'возила', 'возила'),
      ));
    }
    if (mostSharedCar) {
      insights.push(insightCard(
        `/car/${encodeURIComponent(mostSharedCar.plate)}`,
        'Возило со најмногу корисници',
        mostSharedCar.plate,
        `${countLabel(mostSharedCar.names.size, 'корисник', 'корисници', 'корисници')} · ${countLabel(mostSharedCar.institutions.size, 'институција', 'институции', 'институции')}`,
        { plate: true },
      ));
    }
    if (topBrand) {
      insights.push(insightCard(
        `/search?q=${encodeURIComponent(topBrand.brand)}`,
        'Најчеста марка',
        topBrand.brand,
        countLabel(topBrand.cars.size, 'возило', 'возила', 'возила'),
      ));
    }
    document.getElementById('overview-insights').innerHTML = insights.join('');

    const topInst = state.institutions.filter((inst) => inst.cars.size > 0).slice(0, 6);
    const maxCars = topInst.length ? topInst[0].cars.size : 1;
    document.getElementById('top-institutions').innerHTML = topInst.length
      ? topInst.map((inst) => {
        const width = Math.max(2, Math.round((inst.cars.size / maxCars) * 100));
        return `<a class="bar-row" href="${institutionHref(inst.name)}" title="${esc(inst.name)} · ${countLabel(inst.cars.size, 'возило', 'возила', 'возила')}, ${countLabel(inst.records.length, 'запис', 'записи', 'записи')}">
          <span class="bar-label">${esc(inst.name)}</span>
          <span class="bar-track"><span class="bar-fill" style="width:${width}%"></span></span>
          <span class="bar-value">${inst.cars.size}</span>
        </a>`;
      }).join('')
      : '<div class="empty">Нема возила поврзани со регистрација во податоците.</div>';

    document.getElementById('overview-brands').innerHTML = brandBarsHtml(state.brands, 6);

    const registrationPct = totalRecords ? Math.round((withPlate / totalRecords) * 100) : 0;
    const brandPct = state.cars.length ? Math.round((carsWithBrand / state.cars.length) * 100) : 0;
    document.getElementById('overview-coverage').innerHTML = [
      coverageStat(`${registrationPct}%`, 'записи со регистрација', `${num(withPlate)} од ${num(totalRecords)}`),
      coverageStat(`${brandPct}%`, 'возила со марка', `${num(carsWithBrand)} од ${num(state.cars.length)}`),
      coverageStat(sharedCars, 'споделени возила', 'со повеќе корисници или институции'),
      coverageStat(unusedCars, 'возила без корисник', 'без евидентиран корисник'),
      coverageStat(costCars, 'возила со трошоци', 'имаат податок за гориво'),
    ].join('');
  }

  /* ---------- институции ---------- */

  function renderInstitutionTable() {
    const list = state.institutions;
    const table = document.getElementById('institutions-table');
    resetTableSort(table);
    const tbody = table.querySelector('tbody');

    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="7"><div class="empty">Нема институции во податоците.</div></td></tr>';
    } else {
      tbody.innerHTML = list.map((inst) => {
        const brands = [...inst.brandCounts.entries()]
          .sort((a, b) => b[1].size - a[1].size || a[0].localeCompare(b[0], 'mk'))
          .slice(0, 2)
          .map(([brand]) => brand);
        const brandsHtml = brands.length
          ? brands.map((brand) => `<span>${esc(brand)}</span>`).join('')
          : 'Марката не е евидентирана';
        return `<tr>
          <td data-sort-value="${esc(inst.name)}">
            <a class="text-link" href="${institutionHref(inst.name)}"><strong>${esc(inst.name)}</strong></a>
            <div class="inst-brands">${brandsHtml}</div>
          </td>
          <td class="num">${inst.cars.size}</td>
          <td class="num">${inst.records.length}</td>
          <td class="num">${inst.names.size}</td>
          <td class="num">${inst.has247Cars.size}</td>
          <td class="num">${inst.unassigned.length}</td>
          <td class="num">${inst.unusedCars.size}</td>
        </tr>`;
      }).join('');
    }

    const totalCars = state.cars.length;
    const total247 = state.cars.filter((car) => car.has247).length;
    const totalUnregistered = state.institutions.reduce((sum, inst) => sum + inst.unassigned.length, 0);
    const withCars = state.institutions.filter((inst) => inst.cars.size > 0).length;
    const withCarsVerb = plural(withCars, 'поседува', 'поседуваат', 'поседуваат');
    const usage247Verb = plural(total247, 'се користи', 'се користат', 'се користат');
    const unregisteredVerb = plural(totalUnregistered, 'е без', 'се без', 'се без');
    const summary = `Вкупно ${countLabel(state.institutions.length, 'институција', 'институции', 'институции')}, од кои ${num(withCars)} ${withCarsVerb} ${countLabel(totalCars, 'регистрирано возило', 'регистрирани возила', 'регистрирани возила')}, а ${countLabel(total247, 'возило', 'возила', 'возила')} ${usage247Verb} 24/7. Дополнително, ${countLabel(totalUnregistered, 'запис', 'записи', 'записи')} ${unregisteredVerb} регистрација.`;
    document.getElementById('institutions-summary').textContent = summary;
  }

  function showInstitutionIndex() {
    document.getElementById('institution-index').classList.remove('hidden');
    document.getElementById('institution-detail').classList.add('hidden');
    renderInstitutionTable();
  }

  function showInstitutionRoute(name) {
    const inst = state.institutionMap.get(name);
    const index = document.getElementById('institution-index');
    const detail = document.getElementById('institution-detail');

    if (!inst) {
      index.classList.remove('hidden');
      detail.classList.add('hidden');
      renderInstitutionTable();
      return;
    }

    index.classList.add('hidden');
    detail.classList.remove('hidden');
    detail.innerHTML = renderInstitutionDetail(inst);
    window.scrollTo({ top: 0, behavior: 'auto' });
    const heading = detail.querySelector('h2');
    if (heading) {
      heading.setAttribute('tabindex', '-1');
      heading.focus({ preventScroll: true });
    }
  }

  function institutionCarFlags(car, records) {
    const flags = [];
    if (car.dkskConflicts && car.dkskConflicts.size) {
      flags.push({ tone: 'warn', text: 'ДКСК', title: 'Регистарот на ДКСК има различен податок за оваа ознака.' });
    }
    if (car.brands.size > 1 || car.models.size > 1 || car.years.size > 1) {
      flags.push({ tone: 'warn', text: 'повеќе марки', title: 'Истата ознака има повеќе од една марка, модел или година.' });
    }
    if (records.some(is247)) flags.push({ tone: 'info', text: '24/7' });
    if (records.some((rec) => rec.fuelSpend)) flags.push({ tone: 'info', text: 'има трошоци' });
    if (!records.some((rec) => rec.names.length)) flags.push({ tone: 'warn', text: 'нема корисник' });
    if (records.every((rec) => !rec.basis)) flags.push({ tone: 'warn', text: 'нема правен основ' });
    if (records.every((rec) => !rec.approver)) flags.push({ tone: 'warn', text: 'нема одобрувач' });
    if (records.every((rec) => !hasLimit(rec))) flags.push({ tone: 'warn', text: 'нема лимит на гориво' });
    return flags;
  }

  function renderInstitutionDetail(inst) {
    const byPlate = new Map();
    for (const rec of inst.records) {
      if (!rec.isRealPlate) continue;
      if (!byPlate.has(rec.plate)) byPlate.set(rec.plate, []);
      byPlate.get(rec.plate).push(rec);
    }

    const cars = [...inst.cars]
      .map((plate) => state.carMap.get(plate))
      .filter(Boolean)
      .sort((a, b) => a.plate.localeCompare(b.plate));

    const carRows = cars.map((car) => {
      const records = byPlate.get(car.plate) || [];
      const names = uniq(records.flatMap((rec) => rec.names));
      const usages = uniq(records.map((rec) => rec.usageCategory || rec.usage)).map(usageLabel);
      const usageDetails = uniq(records.map((rec) => rec.usage))
        .filter((value) => !usages.some((category) => isRedundantUsage(category, value)))
        .map(usageLabel);
      const limits = uniq(records.map(limitText));
      const flags = institutionCarFlags(car, records);
      const conflicting = car.brands.size > 1 || car.models.size > 1 || car.years.size > 1;
      const vehicle = vehicleNameHtml(car);
      const fullVehicle = vehicleText(car);
      const vehicleYears = uniq([...car.years]);
      return `<tr>
        <td>${plateButton(car.plate)}</td>
        <td>
          <span title="${esc(fullVehicle)}">${vehicle}</span>
          ${conflicting ? ` ${badge('повеќе марки', 'warn', 'Истата ознака има повеќе од една марка, модел или година.')}` : ''}
        </td>
        <td>${vehicleModelHtml(car)}</td>
        <td>${vehicleYears.length ? esc(vehicleYears.join(' / ')) : '<span class="muted">Не е евидентирана</span>'}</td>
        <td>${chips(names)}</td>
        <td>${chips(usages)}${usageDetails.length ? `<div class="muted">${listText(usageDetails)}</div>` : ''}</td>
        <td>${limits.length ? listText(limits) : '<span class="muted">Нема</span>'}</td>
        <td>${renderFlags(flags)}</td>
      </tr>`;
    }).join('');

    const unassignedRows = inst.unassigned.map((rec) => `<tr>
      <td>${valueOr(rec.user, 'Не е евидентиран корисник')}</td>
      <td>${valueOr(rec.func)}</td>
      <td>${valueOr(usageLabel(rec.usageCategory || rec.usage))}${rec.usageCategory && rec.usage && !isRedundantUsage(rec.usageCategory, rec.usage) ? `<span class="muted"> · ${esc(usageLabel(rec.usage))}</span>` : ''} ${rec.isAllVehicles ? badge('сите возила', 'info') : ''}</td>
      <td>${valueOr(rec.basis)}</td>
    </tr>`).join('');

    const unassignedCard = inst.unassigned.length
      ? `<div class="card">
          <div class="card-head"><div><h3>Записи без регистрација</h3><p class="muted">${countLabel(inst.unassigned.length, 'запис', 'записи', 'записи')} ${plural(inst.unassigned.length, 'не е поврзан', 'не се поврзани', 'не се поврзани')} со конкретно возило</p></div></div>
          <div class="table-wrap tall">
            <table class="data-table">
              <caption class="sr-only">Записи без регистрација за институцијата</caption>
              <thead><tr><th scope="col">Корисник</th><th scope="col">Функција</th><th scope="col">Начин на користење</th><th scope="col">Правен основ</th></tr></thead>
              <tbody>${unassignedRows}</tbody>
            </table>
          </div>
        </div>`
      : '';

    return `<div class="detail-head">
        <div>
          <a class="btn ghost back-link" href="/institutions">← Сите институции</a>
          <h2>${esc(inst.name)}</h2>
        </div>
      </div>

      <div class="kpis">
        ${kpi('Возила', inst.cars.size, 'единствени регистрации')}
        ${kpi('Записи', inst.records.length, 'редови во изворот')}
        ${kpi(
          'Најчеста марка',
          inst.topBrand || 'Нема',
          inst.topBrand ? countLabel(inst.topBrandCount, 'возило', 'возила', 'возила') : '',
        )}
        ${kpi('Возила 24/7', inst.has247Cars.size, 'деноноќно користење')}
      </div>

      <div class="card">
        <div class="card-head">
          <div><h3>Возила и овластени корисници</h3><p class="muted">Секој ред е возило; колоната за корисници ги прикажува евидентираните лица</p></div>
        </div>
        ${cars.length
          ? `<div class="table-wrap">
              <table class="data-table">
                <caption class="sr-only">Возила на институцијата и овластени корисници</caption>
                <thead><tr>
                  <th scope="col">Регистрација</th><th scope="col">Марка</th><th scope="col">Модел</th><th scope="col">Година</th><th scope="col">Овластени корисници</th><th scope="col">Начин на користење</th><th scope="col">Лимит на гориво</th><th scope="col">Ознаки</th>
                </tr></thead>
                <tbody>${carRows}</tbody>
              </table>
            </div>`
          : '<div class="empty">Оваа институција нема возила поврзани со регистрација. Сите записи се прикажани подолу.</div>'}
      </div>

      ${unassignedCard}`;
  }

  /* ---------- профил на возило ---------- */

  function carFlags(car) {
    const flags = [];
    if (car.dkskConflicts.size) {
      const hasConflict = [...car.dkskConflicts.values()].some((entry) => entry.status === 'conflict');
      flags.push({
        tone: 'warn',
        text: hasConflict ? 'Различно од Регистарот на ДКСК' : 'Несовпаѓање со Регистарот на ДКСК',
        title: 'Регистарот на ДКСК има различен податок за оваа ознака.',
      });
    }
    if (car.brands.size > 1 || car.models.size > 1 || car.years.size > 1) {
      flags.push({ tone: 'warn', text: 'конфликтен идентитет', title: 'Оваа ознака има повеќе од една марка, модел или година.' });
    }
    if (car.institutions.size > 1) flags.push({ tone: 'warn', text: `${car.institutions.size} институции` });
    if (car.has247) flags.push({ tone: 'info', text: 'користење 24/7' });
    if (car.hasCost) flags.push({ tone: 'info', text: 'има трошоци' });
    if (car.names.size > 1) flags.push({ tone: 'info', text: `${car.names.size} корисници` });
    if (car.names.size === 0) flags.push({ tone: 'warn', text: 'нема именуван корисник' });
    if (!car.records.some((rec) => rec.basis)) flags.push({ tone: 'warn', text: 'нема правен основ' });
    if (!car.records.some(hasLimit)) flags.push({ tone: 'warn', text: 'нема лимит на гориво' });
    if (!car.records.some((rec) => rec.approver)) flags.push({ tone: 'warn', text: 'нема одобрувач' });
    if (!car.brands.size) flags.push({ tone: 'warn', text: 'нема марка' });
    if (!car.years.size) flags.push({ tone: 'warn', text: 'нема година' });
    return flags;
  }

  function renderCarProfile(car) {
    const records = [...car.records].sort(
      (a, b) => a.subject.localeCompare(b.subject) || a.user.localeCompare(b.user) || Number(a.sourceRow) - Number(b.sourceRow),
    );
    const institutions = [...car.institutions];
    const brands = uniq([...car.brands]);
    const models = uniq([...car.models]);
    const years = uniq([...car.years]);
    const usages = uniq([...car.usages]).map(usageLabel);
    const limits = uniq(records.map(limitText));
    const approvers = uniq(records.map((rec) => rec.approver));
    const mileage = uniq(records.map((rec) => rec.mileageLog));
    const travelOrders = uniq(records.map((rec) => rec.travelOrder));
    const fuelSpend = uniq(records.map((rec) => rec.fuelSpend));
    const privateMonthly = uniq(records.map((rec) => rec.privateMonthly));
    const restrictions = uniq(records.map((rec) => rec.restrictions));
    const extraUsages = uniq(records.map((rec) => rec.usage))
      .filter((value) => !usages.some((category) => isRedundantUsage(category, value)))
      .map(usageLabel);
    const flags = carFlags(car);

    const combos = new Map();
    for (const rec of records) {
      const key = [rec.brand, rec.model, rec.year].join('|');
      if (!combos.has(key)) {
        combos.set(key, {
          brand: rec.brand,
          model: rec.model,
          year: rec.year,
          records: 0,
        });
      }
      combos.get(key).records += 1;
    }
    const comboRows = [...combos.values()]
      .sort((a, b) => a.brand.localeCompare(b.brand, 'mk')
        || a.model.localeCompare(b.model, 'mk')
        || a.year.localeCompare(b.year, 'mk', { numeric: true }))
      .map((combo) => `<tr>
        <td>${valueOr(combo.brand, 'Не е евидентирана')}</td>
        <td>${valueOr(combo.model, 'Не е евидентиран')}</td>
        <td>${valueOr(combo.year, 'Не е евидентирана')}</td>
        <td class="num">${combo.records}</td>
      </tr>`).join('');
    const singleCombo = combos.size === 1 ? [...combos.values()][0] : null;
    const profileSubtitle = singleCombo
      ? vehicleComboText(singleCombo.brand, singleCombo.model, singleCombo.year)
      : `${countLabel(combos.size, 'комбинација', 'комбинации', 'комбинации')} на марка, модел и година`;

    const basisMap = new Map();
    for (const rec of records) {
      const key = rec.basis || '';
      if (!basisMap.has(key)) {
        basisMap.set(key, { basis: rec.basis, records: 0, names: new Set(), approvers: new Set() });
      }
      const entry = basisMap.get(key);
      entry.records += 1;
      rec.names.forEach((name) => entry.names.add(name));
      if (rec.approver) entry.approvers.add(rec.approver);
    }
    const basisRows = [...basisMap.values()]
      .sort((a, b) => {
        if (!a.basis && b.basis) return 1;
        if (a.basis && !b.basis) return -1;
        return a.basis.localeCompare(b.basis, 'mk') || b.records - a.records;
      })
      .map((entry) => `<tr>
        <td>${valueOr(entry.basis, 'Не е евидентиран')}</td>
        <td>${entry.approvers.size ? listText([...entry.approvers]) : '<span class="muted">Не е евидентиран</span>'}</td>
        <td class="num">${entry.names.size}</td>
        <td class="num">${entry.records}</td>
      </tr>`).join('');

    const notes = [];
    if (car.brands.size > 1 || car.models.size > 1 || car.years.size > 1) {
      const conflictParts = [];
      if (brands.length > 1) conflictParts.push(countLabel(brands.length, 'марка', 'марки', 'марки'));
      if (models.length > 1) conflictParts.push(countLabel(models.length, 'модел', 'модели', 'модели'));
      if (years.length > 1) conflictParts.push(countLabel(years.length, 'година', 'години', 'години'));
      notes.push(`Оваа ознака е поврзана со ${conflictParts.join(', ')}. Комбинациите се прикажани во табелата „Марка, модел и година“. Ова често значи дека изворот споил една ознака со различни возила; проверете пред да ја третирате како едно возило.`);
    }
    if (car.institutions.size > 1) {
      notes.push(`Ознаката се појавува под ${countLabel(car.institutions.size, 'институција', 'институции', 'институции')}. Проверете дали е споделено возило или грешка при внес.`);
    }
    if (car.has247) notes.push('Возилото е евидентирано како користено 24/7.');
    if (car.names.size > 10) notes.push(`Возило за заедничко користење: ${car.names.size} различни корисници.`);
    if (!records.some((rec) => rec.basis)) notes.push('Нема правен основ за ниту едно овластување.');
    if (!records.some(hasLimit)) notes.push('Нема евидентиран лимит на гориво за ниту едно овластување.');
    if (!records.some((rec) => rec.approver)) notes.push('Нема евидентирано лице за одобрување.');
    if (!car.brands.size) notes.push('Марката не е евидентирана.');
    if (!car.years.size) notes.push('Годината не е евидентирана.');
    if (car.dkskConflicts.size) {
      for (const entry of car.dkskConflicts.values()) {
        const label = entry.status === 'conflict' ? 'Различно од Регистарот на ДКСК' : 'Несовпаѓање со Регистарот на ДКСК';
        const vehicle = [entry.brand, entry.model].filter(Boolean).join(' ') || entry.make;
        const value = [
          vehicle,
          entry.year ? `(${entry.year})` : '',
          entry.institution ? `во ${entry.institution}` : '',
        ].filter(Boolean).join(' ');
        notes.push(`<strong>${esc(label)}:</strong> Регистарот на ДКСК наведува ${esc(value)}. Оригиналните податоци од data.gov.mk се задржани.`);
      }
    }
    if (!notes.length) notes.push('Нема значајни предупредувања за оваа ознака.');

    const driverRows = records.map((rec) => `<tr>
      <td>${valueOr(rec.user, 'Не е евидентиран корисник')}</td>
      <td>${valueOr(rec.func)}</td>
      ${car.institutions.size > 1 ? `<td>${instButton(rec.subject)}</td>` : ''}
      <td>${valueOr(usageLabel(rec.usageCategory || rec.usage))}${rec.usageCategory && rec.usage && !isRedundantUsage(rec.usageCategory, rec.usage) ? `<span class="muted"> · ${esc(usageLabel(rec.usage))}</span>` : ''}</td>
      <td>${valueOr(rec.basis)}</td>
      <td>${valueOr(rec.approver)}</td>
    </tr>`).join('');

    const records247 = records.filter(is247).length;
    const usage247Note = car.has247
      ? `${num(records247)} од вкупно ${countLabel(records.length, 'овластување', 'овластувања', 'овластувања')}`
      : 'нема овластување со 24/7';
    const namesNote = car.names.size ? 'различни имиња' : 'нема евидентирани имиња';
    const noBasisKpi = car.noBasis
      ? kpi(
        'Без правен основ',
        car.noBasis,
        `од вкупно ${countLabel(records.length, 'запис', 'записи', 'записи')}`,
      )
      : '';

    return `<div class="card profile-head">
        <div>
          <div class="eyebrow">Регистарска ознака</div>
          <h3 class="profile-plate plate-mark"><span class="plate-band" aria-hidden="true">NMK</span><span class="plate-text">${esc(car.plate)}</span></h3>
          <p class="profile-sub">${esc(profileSubtitle)}</p>
          <div class="badges">${renderFlags(flags)}</div>
        </div>
        <div class="profile-actions">
          <button class="icon-button small" type="button" id="copy-plate" aria-label="Копирај ознака" title="Копирај ознака">
            <svg class="copy-icon" xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
              <path fill-rule="evenodd" d="M4 2a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zm2-1a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V2a1 1 0 0 0-1-1zM2 5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-1h1v1a2 2 0 0 1-2 2H2a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h1v1z"/>
            </svg>
            <svg class="copied-icon" xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
              <path d="M13.854 3.646a.5.5 0 0 1 0 .708l-7 7a.5.5 0 0 1-.708 0l-3.5-3.5a.5.5 0 1 1 .708-.708L6.5 10.293l6.646-6.647a.5.5 0 0 1 .708 0"/>
            </svg>
          </button>
          <div class="share-links" id="car-share-links" role="group" aria-label="Сподели го возилото"></div>
        </div>
      </div>

      <div class="kpis">
        ${kpi('Записи за овластување', records.length, 'редови за оваа ознака')}
        ${kpi('Корисници', car.names.size, namesNote)}
        ${kpi('Институции', car.institutions.size, 'во изворот')}
        ${kpi('Користење 24/7', car.has247 ? 'Да' : 'Не', usage247Note)}
        ${noBasisKpi}
      </div>

      <div class="card">
        <div class="card-head">
          <div><h3>Марка, модел и година</h3><p class="muted">Секој ред е комбинација евидентирана во изворот</p></div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <caption class="sr-only">Марка, модел и година за регистарската ознака</caption>
            <thead><tr><th scope="col">Марка</th><th scope="col">Модел</th><th scope="col">Година</th><th scope="col" class="num">Записи во изворот</th></tr></thead>
            <tbody>${comboRows}</tbody>
          </table>
        </div>
      </div>

      <div class="grid two">
        <div class="card">
          <div class="card-head"><div><h3>Возило и институции</h3><p class="muted">Што е евидентирано за оваа ознака</p></div></div>
          <dl class="facts">
            <dt>${institutions.length === 1 ? 'Одговорна институција' : 'Одговорни институции'}</dt><dd>${institutions.length ? institutions.map(instButton).join(' ') : '<span class="muted">Не е евидентирано</span>'}</dd>
            <dt>Начин на користење</dt><dd>${chips(usages)}</dd>
            ${extraUsages.length ? `<dt>Опис на користење (извор)</dt><dd>${listText(extraUsages)}</dd>` : ''}
            <dt>Лимит на гориво</dt><dd>${listText(limits)}</dd>
            <dt>Ограничувања</dt><dd>${listText(restrictions)}</dd>
            <dt>Евиденција за поминати км</dt><dd>${listText(mileage)}</dd>
            <dt>Патен налог</dt><dd>${listText(travelOrders)}</dd>
            <dt>Одобрувач</dt><dd>${listText(approvers)}</dd>
            <dt>Потрошен износ за гориво</dt><dd>${listText(fuelSpend)}</dd>
            <dt>Месечен износ за приватно користење</dt><dd>${listText(privateMonthly)}</dd>
            ${car.dkskChecks.size ? `<dt>Проверка на ДКСК</dt><dd>${dkskCheckHtml(car)}</dd>` : ''}
          </dl>
        </div>

        <div class="card">
          <div class="card-head"><div><h3>Зошто ова возило е значајно</h3><p class="muted">Автоматски проверки</p></div></div>
          <ul class="flag-list">${notes.map((note) => `<li>${note}</li>`).join('')}</ul>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div><h3>Овластени корисници</h3><p class="muted">${countLabel(records.length, 'запис', 'записи', 'записи')} за овластување; корисникот и функцијата се прикажани како во изворот</p></div>
        </div>
        <div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Овластени корисници за регистарската ознака</caption>
            <thead><tr>
              <th scope="col">Корисник</th><th scope="col">Функција</th>${car.institutions.size > 1 ? '<th scope="col">Институција</th>' : ''}<th scope="col">Начин на користење</th><th scope="col">Правен основ</th><th scope="col">Одобрувач</th>
            </tr></thead>
            <tbody>${driverRows}</tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div><h3>Правен основ и овластувања</h3><p class="muted">Групирано по правен основ</p></div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <caption class="sr-only">Правен основ и овластувања за регистарската ознака</caption>
            <thead><tr><th scope="col">Правен основ</th><th scope="col">Одобрувач</th><th scope="col" class="num">Корисници</th><th scope="col" class="num">Записи во изворот</th></tr></thead>
            <tbody>${basisRows}</tbody>
          </table>
        </div>
      </div>`;
  }

  function normalizePlateInput(value) {
    const text = String(value ?? '').toUpperCase().split('').map((ch) => PLATE_LOOKALIKES[ch] || ch).join('');
    const compact = text.replace(/[^A-Z0-9]/g, '');
    const match = compact.match(/^([A-Z]{2})(\d{2,4})([A-Z0-9]{2})$/);
    return match ? `${match[1]}-${match[2]}-${match[3]}` : compact;
  }

  function renderCarRoute(raw) {
    const input = clean(raw);
    const profile = document.getElementById('car-profile');
    profile.innerHTML = '';
    currentCarPlate = '';

    if (!input) {
      profile.classList.remove('hidden');
      profile.innerHTML = '<div class="empty" role="status">Користете го пребарувањето за да најдете возило.</div>';
      return;
    }

    const plate = normalizePlateInput(input);
    const car = state.carMap.get(plate) || state.carMap.get(input.toUpperCase());

    if (!car) {
      profile.classList.remove('hidden');
      const suggestions = state.cars
        .filter((candidate) => candidate.plate.includes(plate) || candidate.plate.includes(input.toUpperCase()))
        .slice(0, 8);
      profile.innerHTML = `<div class="empty" role="status">Нема возило со ознака <strong>${esc(input)}</strong>.` +
        (suggestions.length
          ? ` Обидете се со: ${suggestions.map((candidate) => `<a class="text-link" href="/car/${encodeURIComponent(candidate.plate)}">${esc(candidate.plate)}</a>`).join(', ')}`
          : '') +
        '</div>';
      return;
    }

    currentCarPlate = car.plate;
    profile.classList.remove('hidden');
    profile.innerHTML = renderCarProfile(car);
    const pageShareLinks = document.getElementById('page-share-links');
    const carShareLinks = document.getElementById('car-share-links');
    if (pageShareLinks && carShareLinks) carShareLinks.innerHTML = pageShareLinks.innerHTML;
    const heading = profile.querySelector('.profile-plate');
    if (heading) {
      heading.setAttribute('tabindex', '-1');
      heading.focus({ preventScroll: true });
    }
    enhanceTables();
  }

  /* ---------- пребарување ---------- */

  function renderSearchResults(query) {
    const q = clean(query);
    const summary = document.getElementById('search-summary');
    const results = document.getElementById('search-results');

    if (!q) {
      summary.textContent = 'Внесете поим за пребарување.';
      results.innerHTML = '<div class="empty">Можете да пребарувате по институција, регистарска ознака или име на корисник.</div>';
      return;
    }

    const ql = searchFold(q) || q.toLocaleLowerCase('mk');
    const plateKey = searchFold(q).replace(/[^a-z0-9]/g, '');
    const plateLike = plateKey.length >= 4 && /[a-z]/.test(plateKey) && /\d/.test(plateKey);

    const institutions = state.institutions.filter((inst) => searchFold(inst.name).includes(ql));
    const cars = state.cars.filter((car) => (
      (plateLike && searchFold(car.plate).replace(/[^a-z0-9]/g, '').includes(plateKey))
      || [...car.brands].some((brand) => brandSearchText(brand).includes(ql))
      || [...car.institutions].some((name) => searchFold(name).includes(ql))
      || [...car.names].some((name) => searchFold(name).includes(ql))
      || car.records.some((rec) => searchFold(rec.func).includes(ql))
    ));
    const drivers = state.drivers.filter((driver) => (
      searchFold(driver.name).includes(ql)
      || [...driver.functions].some((func) => searchFold(func).includes(ql))
    ));

    summary.textContent = `Резултати: ${countLabel(institutions.length, 'институција', 'институции', 'институции')}, ${countLabel(cars.length, 'возило', 'возила', 'возила')} и ${countLabel(drivers.length, 'корисник', 'корисници', 'корисници')} за „${q}“.`;

    const blocks = [];

    if (institutions.length) {
      blocks.push(`<section class="result-section" aria-labelledby="results-institutions">
        <h3 id="results-institutions">Институции <span class="muted">(${num(institutions.length)})</span></h3>
        <div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Пронајдени институции</caption>
            <thead><tr><th scope="col">Институција</th><th scope="col" class="num">Возила</th><th scope="col" class="num">Записи</th></tr></thead>
            <tbody>${institutions.map((inst) => `<tr>
              <td><a class="text-link" href="${institutionHref(inst.name)}"><strong>${esc(inst.name)}</strong></a></td>
              <td class="num">${inst.cars.size}</td>
              <td class="num">${inst.records.length}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>`);
    }

    if (cars.length) {
      blocks.push(`<section class="result-section" aria-labelledby="results-cars">
        <h3 id="results-cars">Возила <span class="muted">(${num(cars.length)})</span></h3>
        <div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Пронајдени возила</caption>
            <thead><tr><th scope="col">Регистрација</th><th scope="col">Марка</th><th scope="col">Модел</th><th scope="col">Година</th><th scope="col">Институција</th><th scope="col" class="num">Корисници</th></tr></thead>
            <tbody>${cars.map((car) => `<tr>
              <td>${plateWithDksk(car)}</td>
              <td><span title="${esc(vehicleText(car))}">${vehicleNameHtml(car)}</span></td>
              <td>${vehicleModelHtml(car)}</td>
              <td>${car.years.size ? listText([...car.years]) : '<span class="muted">Не е евидентирана</span>'}</td>
              <td>${[...car.institutions].slice(0, 2).map((name) => esc(name)).join(' · ')}${car.institutions.size > 2 ? ` +${car.institutions.size - 2}` : ''}</td>
              <td class="num">${car.names.size}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>`);
    }

    if (drivers.length) {
      blocks.push(`<section class="result-section" aria-labelledby="results-drivers">
        <h3 id="results-drivers">Корисници <span class="muted">(${num(drivers.length)})</span></h3>
        <div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Пронајдени корисници</caption>
            <thead><tr><th scope="col">Корисник</th><th scope="col">Функции</th><th scope="col">Институции</th><th scope="col">Возила</th></tr></thead>
            <tbody>${drivers.map((driver) => `<tr>
              <td><strong>${esc(driver.name)}</strong></td>
              <td>${chips([...driver.functions])}</td>
              <td>${[...driver.institutions].slice(0, 2).map((name) => esc(name)).join(' · ')}${driver.institutions.size > 2 ? ` +${driver.institutions.size - 2}` : ''}</td>
              <td>${chips([...driver.plates])}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>
      </section>`);
    }

    results.innerHTML = blocks.length
      ? blocks.join('')
      : `<div class="empty">Нема резултати за „${esc(q)}“.</div>`;
  }

  /* ---------- возила ---------- */

  function renderVehicles() {
    const table = document.getElementById('vehicles-table');
    resetTableSort(table);
    const tbody = table.querySelector('tbody');

    const rows = state.cars.map((car) => {
      const yearValues = uniq([...car.years]);
      const institutions = [...car.institutions];
      return `<tr>
        <td>${plateWithDksk(car)}</td>
        <td><span title="${esc(vehicleText(car))}">${vehicleNameHtml(car)}</span></td>
        <td>${vehicleModelHtml(car)}</td>
        <td>${yearValues.length ? esc(yearValues.join(' / ')) : '<span class="muted">Не е евидентирана</span>'}</td>
        <td>${institutions.map((name) => instButton(name)).join(' · ')}</td>
        <td class="num">${car.names.size}</td>
        <td>${car.has247 ? 'Да' : 'Не'}</td>
        <td>${car.hasCost ? 'Да' : 'Не'}</td>
      </tr>`;
    }).join('');

    tbody.innerHTML = rows || '<tr><td colspan="8"><div class="empty">Нема регистрирани возила.</div></td></tr>';

    const shared = state.cars.filter((car) => car.shared).length;
    const costCars = state.cars.filter((car) => car.hasCost).length;
    const cars247 = state.cars.filter((car) => car.has247).length;
    document.getElementById('vehicles-summary').textContent = `Вкупно ${countLabel(state.cars.length, 'возило', 'возила', 'возила')}. ${countLabel(shared, 'споделено возило', 'споделени возила', 'споделени возила')}, ${countLabel(costCars, 'возило со трошоци', 'возила со трошоци', 'возила со трошоци')} и ${countLabel(cars247, 'возило', 'возила', 'возила')} со користење 24/7.`;
  }

  /* ---------- марки ---------- */

  function renderBrands() {
    const brands = state.brands;
    const knownCars = state.cars.filter((car) => car.brands.size > 0);
    const institutionsWithBrands = state.institutions.filter((inst) => inst.brandCounts.size > 0).length;
    const topBrand = brands[0];

    document.getElementById('brand-kpis').innerHTML = [
      kpi('Марки', brands.length, 'различни евидентирани марки'),
      kpi('Возила со марка', knownCars.length, `${state.cars.length - knownCars.length} без евидентирана марка`),
      kpi('Најчеста марка', topBrand ? topBrand.brand : 'Нема', topBrand ? countLabel(topBrand.cars.size, 'возило', 'возила', 'возила') : ''),
      kpi('Институции со марка', institutionsWithBrands, 'имаат барем едно возило со марка'),
    ].join('');

    document.getElementById('brand-bars').innerHTML = brandBarsHtml(brands);

    const institutionRows = state.institutions
      .filter((inst) => inst.cars.size > 0)
      .map((inst) => {
        const topEntry = [...inst.brandCounts.entries()]
          .sort((a, b) => b[1].size - a[1].size || a[0].localeCompare(b[0], 'mk'))[0];
        const brand = topEntry ? topEntry[0] : '';
        const count = topEntry ? topEntry[1].size : 0;
        const share = inst.cars.size ? Math.round((count / inst.cars.size) * 100) : 0;
        return `<tr>
          <td>${instButton(inst.name)}</td>
          <td class="num">${inst.cars.size}</td>
          <td>${brand ? esc(brand) : '<span class="muted">Не е евидентирана</span>'}</td>
          <td class="num">${count}</td>
          <td class="num">${share}%</td>
          <td>${inst.topModel ? `${esc(inst.topModel)} <span class="muted">(${inst.topModelCount})</span>` : '<span class="muted">Не е евидентиран</span>'}</td>
          <td class="num">${inst.brandCounts.size}</td>
        </tr>`;
      }).join('');

    document.getElementById('brand-institutions').innerHTML = institutionRows
      ? `<div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Најчеста марка по институција</caption>
            <thead><tr><th scope="col">Институција</th><th scope="col" class="num">Возила</th><th scope="col">Најчеста марка</th><th scope="col" class="num">Возила со марка</th><th scope="col" class="num">Удел</th><th scope="col">Најчест модел</th><th scope="col" class="num">Различни марки</th></tr></thead>
            <tbody>${institutionRows}</tbody>
          </table>
        </div>`
      : '<div class="empty">Нема институции со возила.</div>';

    const brandRows = brands.map((entry) => `<tr>
      <td><a class="text-link" href="/search?q=${encodeURIComponent(entry.brand)}">${esc(entry.brand)}</a></td>
      <td>${listText([...entry.models])}</td>
      <td class="num">${entry.cars.size}</td>
      <td class="num">${entry.records}</td>
      <td class="num">${entry.institutions.size}</td>
      <td class="num">${entry.names.size}</td>
    </tr>`).join('');

    document.getElementById('brand-table').innerHTML = brandRows
      ? `<div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Марки со модели, број на возила, институции и корисници</caption>
            <thead><tr><th scope="col">Марка</th><th scope="col">Модели</th><th scope="col" class="num">Возила</th><th scope="col" class="num">Записи</th><th scope="col" class="num">Институции</th><th scope="col" class="num">Корисници</th></tr></thead>
            <tbody>${brandRows}</tbody>
          </table>
        </div>
        <p class="muted" style="margin-top:10px">Возилата со повеќе евидентирани марки се бројат во секоја од нив.</p>`
      : '<div class="empty">Нема евидентирани марки.</div>';
  }

  /* ---------- квалитет на податоци ---------- */

  function renderQuality() {
    const total = state.records.length;
    const noPlate = state.records.filter((rec) => !rec.isRealPlate).length;
    const allVehicles = state.records.filter((rec) => rec.isAllVehicles).length;
    const conflicts = state.cars.filter((car) => car.brands.size > 1 || car.models.size > 1 || car.years.size > 1);
    const cross = state.cars.filter((car) => car.institutions.size > 1);
    const missingYear = state.records.filter((rec) => !rec.year).length;
    const missingBrand = state.records.filter((rec) => !rec.brand).length;
    const missingUsage = state.records.filter((rec) => !rec.usage && !rec.usageCategory).length;
    const missingBasis = state.records.filter((rec) => !rec.basis).length;
    const missingLimit = state.records.filter((rec) => !hasLimit(rec)).length;
    const missingApprover = state.records.filter((rec) => !rec.approver).length;
    const cars247 = state.cars.filter((car) => car.has247).length;
    const recordPct = (count) => `${Math.round((count / total) * 100)}% од записите`;

    document.getElementById('quality-kpis').innerHTML = [
      kpi('Записи', total, 'во нормализираните податоци'),
      kpi('Без регистрација', noPlate, recordPct(noPlate)),
      kpi('Без марка', missingBrand, recordPct(missingBrand)),
      kpi('Без година', missingYear, recordPct(missingYear)),
      kpi('Без начин на користење', missingUsage, recordPct(missingUsage)),
    ].join('');

    const conflictsSubtitle = document
      .querySelector('#quality-conflicts')
      ?.closest('.card')
      ?.querySelector('.card-head .muted');
    if (conflictsSubtitle) {
      conflictsSubtitle.textContent = 'Секоја ознака има повеќе од една марка, модел или година';
    }

    document.getElementById('quality-conflicts').innerHTML = conflicts.length
      ? `<div class="table-wrap">
          <table class="data-table">
            <caption class="sr-only">Ознаки со повеќе од една марка, модел или година</caption>
            <thead><tr><th scope="col">Регистрација</th><th scope="col">Марка / модел</th><th scope="col">Години</th><th scope="col" class="num">Записи</th><th scope="col" class="num">Институции</th></tr></thead>
            <tbody>${conflicts.map((car) => `<tr>
              <td>${plateButton(car.plate)}</td>
              <td>${listText([...car.brands])}${car.models.size ? `<span class="muted"> · ${listText([...car.models])}</span>` : ''}</td>
              <td>${listText([...car.years])}</td>
              <td class="num">${car.records.length}</td>
              <td class="num">${car.institutions.size}</td>
            </tr>`).join('')}</tbody>
          </table>
        </div>`
      : '<div class="empty">Нема пронајдени конфликтни ознаки.</div>';

    const gaps = [
      ['Година', missingYear, 'Возраста на возилото не може да се провери'],
      ['Марка', missingBrand, 'Идентитетот на марката не е познат'],
      ['Начин на користење', missingUsage, 'Нема евидентиран начин на користење'],
      ['Правен основ', missingBasis, 'Нема евидентиран документ'],
      ['Лимит на гориво', missingLimit, 'Нема евидентиран лимит'],
      ['Одобрувач', missingApprover, 'Нема евидентирано лице за одобрување'],
    ];
    document.getElementById('quality-gaps').innerHTML = gaps.map(([label, count, note]) => {
      const pct = Math.round((count / total) * 100);
      return `<div class="gap-row">
        <div><strong>${esc(label)}</strong><span class="muted">${esc(note)}</span></div>
        <div class="gap-meter"><span style="width:${Math.max(2, pct)}%"></span></div>
        <div class="gap-value">${num(count)} <span class="muted">(${pct}%)</span></div>
      </div>`;
    }).join('');

    const groups = state.institutions
      .filter((inst) => inst.unassigned.length)
      .sort((a, b) => b.unassigned.length - a.unassigned.length);

    document.getElementById('quality-unassigned').innerHTML = groups.length
      ? `<div class="table-wrap tall">
          <table class="data-table">
            <caption class="sr-only">Институции со записи без регистрација</caption>
            <thead><tr><th scope="col">Институција</th><th scope="col" class="num">Записи без регистрација</th><th scope="col">Примери</th></tr></thead>
            <tbody>${groups.map((inst) => {
              const examples = uniq(inst.unassigned.flatMap((rec) => rec.names)).slice(0, 3);
              return `<tr>
                <td>${instButton(inst.name)}</td>
                <td class="num">${inst.unassigned.length}</td>
                <td>${examples.length ? chips(examples) : '<span class="muted">Нема имиња на корисници</span>'}</td>
              </tr>`;
            }).join('')}</tbody>
          </table>
        </div>`
      : '<div class="empty">Нема записи без регистрација.</div>';

    const conflictPct = Math.round((conflicts.length / state.cars.length) * 100);
    document.getElementById('quality-notes').innerHTML = `<ul>
      <li>Возила се бројат по единствени ознаки во формат <code>XX-####-XX</code>. ${num(noPlate)} од ${num(total)} ${plural(total, 'запис', 'записи', 'записи')} (${Math.round((noPlate / total) * 100)}%) ${plural(noPlate, 'нема', 'немаат', 'немаат')} регистрација и ${plural(noPlate, 'не е вклучен', 'не се вклучени', 'не се вклучени')} во бројот на возила.</li>
      <li>${countLabel(allVehicles, 'запис', 'записи', 'записи')} со вредност <em>сите возила</em>. Ваквите записи се чуваат на ниво на институција, а не како конкретно возило.</li>
      <li>${countLabel(conflicts.length, 'ознака', 'ознаки', 'ознаки')} (${conflictPct}% од ${num(state.cars.length)}) ${plural(conflicts.length, 'е поврзана', 'се поврзани', 'се поврзани')} со повеќе од една марка, модел или година. Ова често доаѓа од споени ќелии во изворот; проверете пред да ги третирате како едно возило.</li>
      <li>${cross.length ? `${countLabel(cross.length, 'ознака', 'ознаки', 'ознаки')} ${plural(cross.length, 'се појавува', 'се појавуваат', 'се појавуваат')} под повеќе институции.` : 'Ниту една ознака не се појавува под повеќе од една институција во овие податоци.'}</li>
      <li>Годината недостасува во ${num(missingYear)} записи (${Math.round((missingYear / total) * 100)}%), а марката во ${num(missingBrand)} (${Math.round((missingBrand / total) * 100)}%). Затоа анализата на возила се заснова на регистарски ознаки.</li>
      <li>Изворната табела има ${num(SOURCE_STATS.rows)} реда; ${num(SOURCE_STATS.duplicates)} точни дупликати се прикажани еднаш, затоа регистарот содржи ${num(total)} записи.</li>
      <li>Листот <em>SUMIRANO</em> на изворот наведува ${num(SOURCE_STATS.summaryVehicles)} службени возила и ${num(SOURCE_STATS.summary247)} возила 24/7, додека деталната табела содржи ${num(state.cars.length)} единствени ознаки и ${num(cars247)} ознаки со 24/7. Бројките во прегледот се пресметани од деталните записи.</li>
      <li>Бројот на корисници се заснова на различни вредности во полето <code>корисник</code>. Вредност како <em>сите вработени</em> се брои како еден запис, а не како непознат број на луѓе.</li>
    </ul>`;
  }

  /* ---------- рутирање ---------- */

  function currentRoute() {
    return `${location.pathname}${location.search}`;
  }

  function normalizeLegacyUrl() {
    if (location.pathname.endsWith('/index.html')) {
      history.replaceState(null, '', location.pathname.replace(/\/index\.html$/, '/') + location.search + location.hash);
    } else if (location.pathname.endsWith('.html')) {
      // Generated route files are served at extensionless URLs; keep the
      // address bar canonical when a .html file is opened directly.
      history.replaceState(null, '', location.pathname.replace(/\.html$/, '') + location.search + location.hash);
    }
    if (location.hash.startsWith('#/')) {
      history.replaceState(null, '', location.hash.slice(1));
    }
  }

  function parseRoute() {
    const pathname = location.pathname.replace(/\/index\.html$/, '/').replace(/\.html$/, '');
    const raw = pathname.replace(/^\/+|\/+$/g, '');
    const segments = raw.split('/').filter(Boolean).map((part) => {
      try {
        return decodeURIComponent(part);
      } catch {
        return part;
      }
    });
    return { segments, params: new URLSearchParams(location.search) };
  }

  function navigate(path) {
    const target = path.startsWith('/') ? path : `/${path}`;
    const current = currentRoute();
    if (current === target) {
      route();
      return;
    }
    previousPath = current;
    history.pushState(null, '', target);
    route();
  }

  function setTitle(section) {
    const title = `${section} - Регистар на службени возила на РС Македонија`;
    document.title = title;
    document.querySelector('meta[property="og:title"]')?.setAttribute('content', title);
    document.querySelector('meta[name="twitter:title"]')?.setAttribute('content', title);
  }

  function setDescription(description) {
    document.querySelector('meta[name="description"]')?.setAttribute('content', description);
    document.querySelector('meta[property="og:description"]')?.setAttribute('content', description);
    document.querySelector('meta[name="twitter:description"]')?.setAttribute('content', description);
  }

  function setCanonicalUrl(path = '/') {
    const raw = path.startsWith('/') ? path : `/${path}`;
    const clean = raw.replace(/\/+$/, '') || '/';
    const url = new URL(clean, SITE_URL).href;
    const image = new URL('og-image.png', SITE_URL).href;
    const canonical = document.getElementById('canonical-link');
    if (canonical) canonical.href = url;
    document.querySelector('meta[property="og:url"]')?.setAttribute('content', url);
    document.querySelector('meta[property="og:image"]')?.setAttribute('content', image);
    document.querySelector('meta[name="twitter:image"]')?.setAttribute('content', image);
  }

  function setRobots(indexable) {
    const meta = document.querySelector('meta[name="robots"]');
    if (meta) meta.setAttribute('content', indexable ? 'index,follow,max-image-preview:large' : 'noindex,follow');
  }

  function clearSearchInput() {
    const input = document.getElementById('global-search');
    if (!input) return;
    input.value = '';
    input.setCustomValidity('');
    searchQuery = '';
  }

  function updateShareLinks(url = location.href) {
    const title = document.title;
    const targets = {
      x: `https://x.com/intent/post?url=${encodeURIComponent(url)}&text=${encodeURIComponent(title)}`,
      facebook: `https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`,
      linkedin: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`,
      bluesky: `https://bsky.app/intent/compose?text=${encodeURIComponent(`${title} ${url}`)}`,
    };
    document.querySelectorAll('[data-share]').forEach((link) => {
      const target = targets[link.dataset.share];
      if (target) link.href = target;
    });
  }

  function setTheme(theme, persist = false) {
    const light = theme === 'light';
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    const toggle = document.getElementById('theme-toggle');
    if (toggle) {
      const label = light ? 'Вклучи темна тема' : 'Вклучи светла тема';
      toggle.setAttribute('aria-label', label);
      toggle.setAttribute('title', label);
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', light ? '#f4f7fb' : '#0b1220');
    if (persist) {
      try {
        localStorage.setItem('theme', light ? 'light' : 'dark');
      } catch (error) {}
    }
  }

  function initTheme() {
    const toggle = document.getElementById('theme-toggle');
    const current = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
    setTheme(current);
    if (toggle) {
      toggle.addEventListener('click', () => {
        const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
        setTheme(next, true);
      });
    }
  }

  function showView(name) {
    const changed = currentView !== name;
    document.querySelectorAll('.view').forEach((view) => {
      view.classList.toggle('hidden', view.id !== `view-${name}`);
    });
    document.querySelectorAll('#tabs .tab').forEach((tab) => {
      const active = tab.dataset.view === name;
      tab.classList.toggle('active', active);
      if (active) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
    });

    if (changed) {
      currentView = name;
      const view = document.getElementById(`view-${name}`);
      const heading = view?.querySelector('h2');
      if (heading) {
        heading.setAttribute('tabindex', '-1');
        heading.focus({ preventScroll: true });
      }
      window.scrollTo({ top: 0, behavior: 'auto' });
    }
  }

  function openCarDialog() {
    const dialog = document.getElementById('car-dialog');
    if (!dialog) return;
    if (typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute('open', '');
    }
  }

  function route() {
    const { segments, params } = parseRoute();
    const page = segments[0] || 'overview';
    const knownPages = new Set([
      'overview', 'institution', 'institutions', 'car', 'search',
      'vehicles', 'brands', 'quality',
    ]);
    const isKnownPage = knownPages.has(page);
    let routeIndexable = isKnownPage && page !== 'search';
    let canonicalPath = '/';
    const searchPanel = document.getElementById('search-panel');
    const dialog = document.getElementById('car-dialog');

    if (page !== 'search') clearSearchInput();

    // Normalize unsupported path shapes so canonical/robots only ever point at
    // routes that GitHub Pages actually serves.
    if (location.pathname !== '/' && location.pathname.endsWith('/')) {
      history.replaceState(null, '', location.pathname.replace(/\/+$/, '') + location.search);
    }
    if (page === 'overview' && segments.length) {
      history.replaceState(null, '', `/${location.search}`);
    } else if (
      ['institutions', 'vehicles', 'brands', 'quality'].includes(page) &&
      segments.length > 1
    ) {
      history.replaceState(null, '', `/${page}${location.search}`);
    } else if (page === 'search' && segments.length > 1) {
      history.replaceState(null, '', `/search${location.search}`);
    } else if (page === 'institution' && segments.length === 1) {
      history.replaceState(null, '', `/institutions${location.search}`);
      route();
      return;
    }

    if (page === 'car' && !previousPath.startsWith('/car/')) {
      dialogReturnPath = previousPath || '/';
    }
    if (
      page === 'search' &&
      !previousPath.startsWith('/search') &&
      !previousPath.startsWith('/car/')
    ) {
      searchReturnPath = previousPath || '/';
    }

    if (page !== 'search') searchPanel.classList.add('hidden');
    if (page !== 'car' && dialog.open) dialog.close();

    if (page === 'institution') {
      const institutionName = resolveInstitutionName(segments[1] || '');
      const institutionExists = state.institutionMap.has(institutionName);
      if (institutionExists) {
        const slugPath = `/institution/${institutionSlug(institutionName)}`;
        if (location.pathname !== slugPath) {
          history.replaceState(null, '', slugPath + location.search);
        }
      } else {
        routeIndexable = false;
        canonicalPath = '/institutions';
      }
      showView('institutions');
      showInstitutionRoute(institutionName);
      setTitle(institutionExists ? `Институција: ${institutionName}` : 'Институции');
      setDescription(institutionExists
        ? `Службени возила и овластени корисници во ${institutionName}.`
        : 'Список на институции со службени возила и овластени корисници.');
    } else if (page === 'institutions') {
      const legacyQuery = params.get('q');
      if (legacyQuery) {
        navigate(`/search?q=${encodeURIComponent(legacyQuery)}`);
        return;
      }
      showInstitutionIndex();
      showView('institutions');
      setTitle('Институции');
      setDescription('Список на институции со број на службени возила, записи и овластени корисници.');
    } else if (page === 'car') {
      if (!segments[1]) {
        navigate('/');
        return;
      }
      if (!currentView) showView('overview');
      renderCarRoute(segments[1]);
      const carExists = Boolean(currentCarPlate);
      if (carExists) {
        const carPath = `/car/${encodeURIComponent(currentCarPlate)}`;
        if (location.pathname !== carPath) {
          history.replaceState(null, '', carPath + location.search);
        }
      } else {
        routeIndexable = false;
        canonicalPath = '/vehicles';
      }
      openCarDialog();
      setTitle(carExists ? `Профил на возило ${currentCarPlate}` : 'Профил на возило');
      setDescription(carExists
        ? `Профил на службено возило ${currentCarPlate}: институција, марка, користење, лимити и овластени корисници.`
        : 'Профил на службено возило по регистарска ознака.');
    } else if (page === 'search') {
      searchQuery = params.get('q') || '';
      const input = document.getElementById('global-search');
      if (input.value !== searchQuery) {
        input.value = searchQuery;
        input.setCustomValidity('');
      }
      if (!currentView) showView('overview');
      searchPanel.classList.remove('hidden');
      renderSearchResults(searchQuery);
      window.scrollTo({ top: 0, behavior: 'auto' });
      setTitle('Пребарување');
      setDescription(searchQuery
        ? `Резултати од пребарување за „${searchQuery}“ во регистарот на службени возила.`
        : 'Обединето пребарување на институции, возила, корисници и функции.');
      const heading = document.getElementById('search-panel-title');
      if (heading) heading.focus({ preventScroll: true });
    } else if (page === 'vehicles') {
      showView('vehicles');
      renderVehicles();
      setTitle('Возила');
      setDescription('Список на сите регистрирани службени возила со институција, година, корисници и податоци за трошоци.');
    } else if (page === 'brands') {
      showView('brands');
      renderBrands();
      setTitle('Марки');
      setDescription('Најчести марки по институција и вкупно во регистарот на службени возила.');
    } else if (page === 'quality') {
      showView('quality');
      setTitle('За податоците');
      setDescription('Преглед на квалитетот на податоците: записи без регистрација, празни полиња и конфликтни ознаки.');
    } else {
      showView('overview');
      setTitle('Преглед');
      setDescription('Преглед на службените возила по институција, овластените корисници и профилите на возилата. Податоци од Регистарот на ДКСК, објавени на data.gov.mk.');
    }

    if (!routeIndexable) {
      setCanonicalUrl(canonicalPath);
      setRobots(false);
    } else {
      setCanonicalUrl(location.pathname);
      setRobots(true);
    }
    lastPath = currentRoute();
    const shareUrl = routeIndexable || page === 'search'
      ? location.href
      : new URL(canonicalPath, SITE_URL).href;
    updateShareLinks(shareUrl);

    if (focusAfterRoute && page !== 'institution' && page !== 'car' && page !== 'search') {
      const heading = document.querySelector(`#view-${page} .view-head h2`);
      if (heading) {
        heading.setAttribute('tabindex', '-1');
        heading.focus({ preventScroll: true });
      }
    }
    focusAfterRoute = false;
  }

  /* ---------- настани ---------- */

  function fillDatalist() {
    const values = uniq([
      ...state.plates,
      ...state.institutions.map((inst) => inst.name),
      ...state.brands.map((entry) => entry.brand),
    ]);
    datalistValues = new Set(values);
    document.getElementById('plate-list').innerHTML = values
      .map((value) => `<option value="${esc(value)}"></option>`)
      .join('');
  }

  function sortNumber(value) {
    const normalized = value.replace(/\s/g, '').replace(/%/g, '');
    if (/^-?\d+(?:[.,]\d+)?$/.test(normalized)) {
      return Number(normalized.replace(',', '.'));
    }
    return null;
  }

  function resetTableSort(table) {
    table.querySelectorAll('th[aria-sort]').forEach((th) => {
      th.setAttribute('aria-sort', 'none');
      const indicator = th.querySelector('.sort-indicator');
      if (indicator) indicator.textContent = '';
    });
    delete table.dataset.sortIndex;
  }

  function enableTableSorting(table) {
    if (table.dataset.sortReady === '1') return;
    const headerRow = table.tHead?.rows[0];
    const tbody = table.tBodies[0];
    if (!headerRow || !tbody) return;
    table.dataset.sortReady = '1';

    [...headerRow.cells].forEach((cell) => {
      const label = cell.textContent.replace(/\s+/g, ' ').trim();
      if (!label || label === 'Профил' || cell.colSpan > 1) return;

      const content = cell.innerHTML;
      cell.innerHTML = `<button class="sort-button" type="button" aria-label="Сортирај по ${esc(label)}">${content}<span class="sort-indicator" aria-hidden="true"></span></button>`;
      cell.setAttribute('aria-sort', 'none');
      const button = cell.querySelector('.sort-button');

      button.addEventListener('click', () => {
        const headerCells = [...headerRow.cells];
        const index = headerCells.indexOf(cell);
        const direction = cell.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
        headerCells.forEach((th) => {
          th.setAttribute('aria-sort', 'none');
          const indicator = th.querySelector('.sort-indicator');
          if (indicator) indicator.textContent = '';
        });
        cell.setAttribute('aria-sort', direction);
        table.dataset.sortIndex = String(index);
        const indicator = cell.querySelector('.sort-indicator');
        if (indicator) indicator.textContent = direction === 'ascending' ? '▲' : '▼';

        const multiplier = direction === 'ascending' ? 1 : -1;
        const rows = [...tbody.rows];
        rows.sort((a, b) => {
          const aCell = a.cells[index];
          const bCell = b.cells[index];
          const aText = (aCell?.dataset.sortValue || aCell?.textContent || '').replace(/\s+/g, ' ').trim();
          const bText = (bCell?.dataset.sortValue || bCell?.textContent || '').replace(/\s+/g, ' ').trim();
          const aNumber = sortNumber(aText);
          const bNumber = sortNumber(bText);
          if (aNumber !== null && bNumber !== null) return multiplier * (aNumber - bNumber);
          if (aNumber !== null) return -1;
          if (bNumber !== null) return 1;
          if (!aText && bText) return 1;
          if (aText && !bText) return -1;
          return multiplier * aText.localeCompare(bText, 'mk', { numeric: true, sensitivity: 'base' });
        });
        tbody.append(...rows);
      });
    });
  }

  function enhanceTables() {
    document.querySelectorAll('.table-wrap').forEach((wrap) => {
      if (!wrap.hasAttribute('tabindex')) wrap.setAttribute('tabindex', '0');
      if (!wrap.hasAttribute('role')) wrap.setAttribute('role', 'group');
      if (!wrap.hasAttribute('aria-label')) {
        const caption = wrap.querySelector('caption')?.textContent?.trim();
        wrap.setAttribute('aria-label', caption || 'Табела');
      }
    });
    document.querySelectorAll('table.data-table').forEach(enableTableSorting);
  }

  function bindEvents() {
    const skipLink = document.querySelector('.skip-link');
    if (skipLink) {
      skipLink.addEventListener('click', (event) => {
        event.preventDefault();
        document.getElementById('main').focus();
      });
    }

    const globalSearchInput = document.getElementById('global-search');

    globalSearchInput.addEventListener('invalid', () => {
      globalSearchInput.setCustomValidity(
        globalSearchInput.validity.valueMissing ? 'Внесете поим за пребарување.' : '',
      );
    });

    globalSearchInput.addEventListener('input', () => {
      globalSearchInput.setCustomValidity('');
      const value = clean(globalSearchInput.value);
      if (value && datalistValues.has(value)) {
        document.getElementById('global-search-form').requestSubmit();
      }
    });

    document.getElementById('global-search-form').addEventListener('submit', (event) => {
      event.preventDefault();
      const query = clean(globalSearchInput.value);
      if (!query) {
        globalSearchInput.reportValidity();
        return;
      }
      if (!location.pathname.startsWith('/search')) searchReturnPath = currentRoute();
      navigate(`/search?q=${encodeURIComponent(query)}`);
    });

    const closeSearchButton = document.getElementById('close-search-panel');
    if (closeSearchButton) {
      closeSearchButton.addEventListener('click', () => {
        const target = searchReturnPath && searchReturnPath !== currentRoute() ? searchReturnPath : '/';
        focusAfterRoute = true;
        navigate(target);
      });
    }

    const dialog = document.getElementById('car-dialog');
    const closeDialogButton = document.getElementById('close-car-dialog');
    if (dialog) {
      if (closeDialogButton) closeDialogButton.addEventListener('click', () => dialog.close());
      dialog.addEventListener('click', (event) => {
        if (event.target === dialog) dialog.close();
      });
      dialog.addEventListener('close', () => {
        if (location.pathname.startsWith('/car/')) {
          const target = dialogReturnPath && !dialogReturnPath.startsWith('/car/') ? dialogReturnPath : '/';
          focusAfterRoute = true;
          navigate(target);
        }
      });
    }

    document.addEventListener('click', (event) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target.closest('a[href]');
      if (!link || link.target || link.hasAttribute('download')) return;
      const url = new URL(link.href, location.href);
      if (url.origin !== location.origin) return;
      if (url.pathname === location.pathname && url.search === location.search && url.hash) return;
      event.preventDefault();
      navigate(`${url.pathname}${url.search}`);
    });

    document.addEventListener('click', (event) => {
      const copy = event.target.closest('#copy-plate');
      if (copy) {
        const plate = currentCarPlate || document.querySelector('.profile-plate .plate-text')?.textContent?.trim();
        if (plate && navigator.clipboard) {
          navigator.clipboard.writeText(plate).then(() => {
            clearTimeout(copy._copiedTimeout);
            copy.classList.add('copied');
            copy.setAttribute('aria-label', 'Копирано');
            copy.title = 'Копирано';
            copy._copiedTimeout = setTimeout(() => {
              copy.classList.remove('copied');
              copy.setAttribute('aria-label', 'Копирај ознака');
              copy.title = 'Копирај ознака';
            }, 1200);
          }).catch(() => {});
        }
      }
    });

    window.addEventListener('popstate', () => {
      previousPath = lastPath;
      route();
    });
  }

  async function init() {
    initTheme();
    normalizeLegacyUrl();
    previousPath = lastPath = currentRoute();
    setCanonicalUrl(location.pathname);
    updateShareLinks();
    const statsPromise = fetch('/source-stats.json', { cache: 'no-store' })
      .then((response) => (response.ok ? response.json() : null))
      .catch(() => null);
    try {
      const response = await fetch('/data.csv', { cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const rows = parseCSV(await response.text());
      if (!rows.length) throw new Error('data.csv не содржи записи');

      applySourceStats(await statsPromise);
      buildData(rows);
      fillDatalist();
      renderOverview();
      renderInstitutionTable();
      renderQuality();
      bindEvents();
      enhanceTables();

      new MutationObserver(() => enhanceTables()).observe(document.body, { childList: true, subtree: true });

      document.body.classList.remove('is-loading');
      document.getElementById('loading').classList.add('hidden');

      route();
    } catch (error) {
      document.body.classList.remove('is-loading');
      document.getElementById('loading').classList.add('hidden');
      const box = document.getElementById('error');
      box.classList.remove('hidden');
      box.innerHTML = `Не можат да се вчитаат податоците <code>data.csv</code> (${esc(error.message)}).<br>
        Ако датотеката е отворена директно, стартувајте локален сервер во папката <code>app</code>:
        <code>python3 serve.py 8000</code>, потоа отворете <code>http://localhost:8000</code>.`;
    }
  }

  init();
})();
