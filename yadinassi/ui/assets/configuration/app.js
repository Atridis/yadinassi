/* Yadinassi Configuration forms. MIT license: LICENSE.txt. */
const __formClient = (() => {
/** Bounded form-only renderer protocol. No runtime, BSL or storage dependency. */
const PROTOCOL = 'yadinassi-form-ui/1';
const LIMITS = Object.freeze({bytes: 131072, messages: 64,
  counter: Number.MAX_SAFE_INTEGER, dateTicks: '3155378975990000'});
const ERROR_MESSAGES = Object.freeze({
  reference_refused: 'The reference selection was refused. Review the current value and choose again.',
  invalid_request: 'The host rejected this request. The displayed state is authoritative.',
  stale_revision: 'The form changed elsewhere. Review the latest state before another action.',
  event_failed: 'The handler returned an error. Completed changes are shown below.',
  closed: 'This form session is closed.',
  outcome_unknown: 'The host cannot determine the outcome. This session is locked; do not repeat the action.',
  busy: 'Another request is in progress. No additional action was sent.',
  request_limit: 'The session request limit has been reached. No additional action was sent.',
  transport: 'Connection interrupted or response invalid. The outcome may be unknown. Refresh state before another action; do not repeat the action.',
  invalid_input: 'Enter a supported value within the field limit.',
  unavailable: 'This control is unavailable or read-only.',
  draft_hidden: 'Unsubmitted inputs are on another page. Return to that page and apply them before running this action.',
  owned_child_open: 'Finish or close the owned form before editing its owner.',
  draft_changed: 'The host changed or removed a pending edit. Review the latest values before running the action again.',
  session_missing: 'Reopen the complete URL printed by the launcher to reconnect. The session key is not stored in this browser.',
});
class FormError extends Error {
  constructor(code) { super(ERROR_MESSAGES[code] || ERROR_MESSAGES.transport); this.name = 'FormError'; this.code = code; }
}
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value) &&
  [Object.prototype, null].includes(Object.getPrototypeOf(value));
const keys = (value, names) => record(value) && Object.keys(value).length === names.length &&
  names.every(name => Object.hasOwn(value, name));
const integer = value => Number.isInteger(value) && value >= 0 && value <= LIMITS.counter;
function validText(value, maximum = LIMITS.bytes) {
  if (typeof value !== 'string' || value.length > maximum) return false;
  // TextEncoder substitutes lone surrogates. Reject them instead of silently changing data.
  for (let index = 0; index < value.length; index++) {
    const code = value.charCodeAt(index);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(++index);
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
    } else if (code >= 0xdc00 && code <= 0xdfff) return false;
  }
  return new TextEncoder().encode(value).length <= maximum;
}
/** Python Decimal's finite canonical spelling, calculated entirely from text. */
function decimalText(input) {
  if (typeof input !== 'string' || input.length > 144) throw new FormError('invalid_input');
  const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d{1,5}))?$/.exec(input);
  if (!match || match[0] !== input) throw new FormError('invalid_input');
  const fraction = match[3] ?? match[4] ?? '';
  let digits = ((match[2] || '') + fraction).replace(/^0+/, '') || '0';
  // Only the small, bounded exponent is an integer. The coefficient never enters JS Number.
  const exponent = Number(match[5] || '0') - fraction.length;
  if (digits.length > 128 || Math.abs(exponent) > 4096) throw new FormError('invalid_input');
  const adjusted = digits.length + exponent - 1;
  let result;
  if (exponent <= 0 && adjusted >= -6) {
    const split = digits.length + exponent;
    result = exponent === 0 ? digits : split > 0 ? digits.slice(0, split) + '.' + digits.slice(split)
      : '0.' + '0'.repeat(-split) + digits;
  } else {
    result = digits[0] + (digits.length > 1 ? '.' + digits.slice(1) : '') + 'E' + (adjusted >= 0 ? '+' : '') + adjusted;
  }
  result = (match[1] === '-' ? '-' : '') + result;
  if (result.length > 144) throw new FormError('invalid_input');
  return result;
}
const SECOND = 10000n, DAY = 86400n * SECOND;
// Scalar replication excludes MAX_TICKS. Use the same conservative envelope
// for fields and cells; exact values outside it remain display-only.
const EDIT_DATE_MAX = BigInt(LIMITS.dateTicks) - SECOND;
const leap = year => year % 4n === 0n && (year % 100n !== 0n || year % 400n === 0n);
const monthDays = (year, month) => month === 2n ? (leap(year) ? 29n : 28n) : [4n, 6n, 9n, 11n].includes(month) ? 30n : 31n;
const yearDays = year => { const prior = year - 1n; return prior * 365n + prior / 4n - prior / 100n + prior / 400n; };
function dateFits(value, editor) {
  const ticks = BigInt(value.ticks);
  return ticks <= EDIT_DATE_MAX && ticks % SECOND === 0n &&
    (editor.parts !== 'date' || ticks % DAY === 0n) && (editor.parts !== 'time' || ticks < DAY);
}
function dateInput(input, editor) {
  if (input === '') return {type: 'Date', ticks: '0'};
  if (typeof input !== 'string') throw new FormError('invalid_input');
  const pattern = editor.parts === 'date' ? /^(\d{4})-(\d{2})-(\d{2})$/ : editor.parts === 'time' ? /^(\d{2}):(\d{2}):(\d{2})$/
    : /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})$/;
  const match = pattern.exec(input);
  if (!match || match[0] !== input) throw new FormError('invalid_input');
  const parts = match.slice(1).map(BigInt);
  const [year, month, day] = editor.parts === 'time' ? [1n, 1n, 1n] : parts;
  const [hour, minute, second] = editor.parts === 'date' ? [0n, 0n, 0n] : editor.parts === 'time' ? parts : parts.slice(3);
  if (year < 1n || year > 9999n || month < 1n || month > 12n || day < 1n || day > monthDays(year, month) ||
      hour > 23n || minute > 59n || second > 59n) throw new FormError('invalid_input');
  let days = yearDays(year) + day - 1n;
  for (let m = 1n; m < month; m++) days += monthDays(year, m);
  const value = {type: 'Date', ticks: String(days * DAY + (hour * 3600n + minute * 60n + second) * SECOND)};
  if (!dateFits(value, editor)) throw new FormError('invalid_input');
  return value;
}
function dateText(value, editor) {
  const ticks = BigInt(value.ticks);
  if (ticks === 0n) return ''; // Empty, year-one midnight and time zero share one BSL value.
  const pad = (value, size = 2) => String(value).padStart(size, '0');
  const seconds = ticks / SECOND % 86400n;
  const time = pad(seconds / 3600n) + ':' + pad(seconds / 60n % 60n) + ':' + pad(seconds % 60n);
  if (editor.parts === 'time') return time;
  let low = 1n, high = 10000n, days = ticks / DAY;
  while (low + 1n < high) { const middle = (low + high) / 2n; if (yearDays(middle) <= days) low = middle; else high = middle; }
  days -= yearDays(low); let month = 1n;
  while (days >= monthDays(low, month)) { days -= monthDays(low, month); month++; }
  const date = pad(low, 4) + '-' + pad(month) + '-' + pad(days + 1n);
  return editor.parts === 'date' ? date : date + 'T' + time;
}
function numberFits(value, editor) {
  const match = /^(-?)(\d+)(?:\.(\d+))?(?:E([+-]?\d+))?$/.exec(value);
  let digits = (match[2] + (match[3] || '')).replace(/^0+/, '');
  if (!digits) return true; // Signed zero does not violate Nonnegative.
  if (editor.nonnegative && match[1]) return false;
  if (!editor.digits) return true; // Unqualified Number, not an integer-only editor.
  let exponent = Number(match[4] || '0') - (match[3] || '').length;
  const trailing = digits.length - digits.replace(/0+$/, '').length;
  digits = digits.slice(0, digits.length - trailing); exponent += trailing;
  return exponent >= -editor.scale && digits.length + exponent <= editor.digits - editor.scale;
}
function validateEditor(editor, type, value) {
  const bounded = (value, max) => Number.isInteger(value) && value >= 0 && value <= max;
  const valid = type === 'Date' ? keys(editor, ['kind', 'parts']) && editor.kind === 'date' && ['dateTime', 'date', 'time'].includes(editor.parts)
    : type === 'Number' ? keys(editor, ['kind', 'digits', 'scale', 'nonnegative']) && editor.kind === 'number' &&
      bounded(editor.digits, 128) && bounded(editor.scale, editor.digits) && typeof editor.nonnegative === 'boolean'
    : type === 'String' ? keys(editor, ['kind', 'length', 'fixed']) && editor.kind === 'string' &&
      bounded(editor.length, 65536) && typeof editor.fixed === 'boolean' && (editor.length !== 0 || !editor.fixed) : false;
  if (!valid || value && value.type !== type) throw new FormError('transport');
  // Qualifiers describe the actual value, not a requested conversion. Do not
  // accept a descriptor that would hide nonzero components or change its type.
  if (value && (type === 'Date' && (editor.parts === 'date' && BigInt(value.ticks) % DAY !== 0n ||
        editor.parts === 'time' && BigInt(value.ticks) >= DAY) ||
      type === 'Number' && !numberFits(value.value, editor) ||
      type === 'String' && editor.length && (value.value.length > editor.length || editor.fixed && value.value.length !== editor.length)))
    throw new FormError('transport');
}
function validateScalar(value) {
  if (!record(value) || typeof value.type !== 'string') throw new FormError('transport');
  switch (value.type) {
    case 'Undefined': case 'Null': if (keys(value, ['type'])) return value; break;
    case 'String': if (keys(value, ['type', 'value']) && validText(value.value)) return value; break;
    case 'Boolean': if (keys(value, ['type', 'value']) && typeof value.value === 'boolean') return value; break;
    case 'Number':
      if (keys(value, ['type', 'value'])) {
        try { if (decimalText(value.value) === value.value) return value; } catch { /* Reject noncanonical scalars. */ }
      }
      break;
    case 'FormCatalogRef': case 'FormEnumRef':
      if (keys(value, ['type', 'scope', 'target', 'key', 'text']) &&
          typeof value.scope === 'string' && /^[0-9a-f]{32}$/.test(value.scope) &&
          Number.isInteger(value.target) && value.target >= 1 && value.target <= 128 &&
          (value.key === null || typeof value.key === 'string' && /^[0-9a-f]{32}$/.test(value.key)) &&
          validText(value.text)) return value;
      break;
    case 'Date':
      if (keys(value, ['type', 'ticks']) && typeof value.ticks === 'string' && value.ticks.length <= 19 &&
          /^(?:0|[1-9][0-9]*)$/.test(value.ticks) && String(BigInt(value.ticks)) === value.ticks && BigInt(value.ticks) <= BigInt(LIMITS.dateTicks)) return value;
      break;
  }
  throw new FormError('transport');
}
function validateSnapshot(state) {
  const shape = ['kind', 'revision', 'lifecycle', 'title', 'uncertain', 'items', 'messages'];
  for (const optional of ['discardCommands', 'dirty']) {
    if (record(state) && Object.hasOwn(state, optional)) shape.push(optional);
  }
  if (!keys(state, shape) ||
      !['form', 'closed'].includes(state.kind) || !integer(state.revision) ||
      !['open', 'cancelled', 'closed', 'failed'].includes(state.lifecycle) ||
      !validText(state.title) || typeof state.uncertain !== 'boolean' ||
      !Array.isArray(state.items) ||
      !Array.isArray(state.messages) || state.messages.length > LIMITS.messages ||
      state.messages.some(message => !validText(message))) throw new FormError('transport');
  if (Object.hasOwn(state, 'dirty') && typeof state.dirty !== 'boolean') throw new FormError('transport');
  if (Object.hasOwn(state, 'discardCommands') && (!Array.isArray(state.discardCommands) ||
      state.discardCommands.some(name => !validText(name) || !name.length) ||
      new Set(state.discardCommands).size !== state.discardCommands.length)) throw new FormError('transport');
  const names = new Set(), tables = new Map(), controlIds = new Set();
  for (const item of state.items) {
    const table = item?.kind === 'table', group = item?.kind === 'group';
    const shape = group ? ['name', 'kind', 'title', 'visible', 'enabled', 'readOnly', 'controlId', 'parent', 'layoutKind', 'orientation', 'showTitle'] : table ? ['name', 'kind', 'title', 'visible', 'enabled', 'readOnly', 'controlId', 'tableId', 'columns', 'rows', 'currentRow']
      : item?.kind === 'decoration' ? ['name', 'kind', 'title', 'visible', 'enabled', 'readOnly']
      : ['name', 'kind', 'title', 'visible', 'enabled', 'readOnly', 'view', 'value'];
    if (!group && record(item) && Object.hasOwn(item, 'parent')) shape.push('parent');
    if (item?.kind === 'field' && Object.hasOwn(item, 'editor')) shape.push('editor');
    if (item?.kind === 'field' && Object.hasOwn(item, 'controlId')) shape.push('controlId');
    if (!keys(item, shape) || !validText(item.name) || !item.name.length || names.has(item.name) ||
        !validText(item.title) || !['field', 'button', 'table', 'group', 'decoration'].includes(item.kind) ||
        ['visible', 'enabled', 'readOnly'].some(name => typeof item[name] !== 'boolean')) throw new FormError('transport');
    names.add(item.name);
    if (Object.hasOwn(item, 'controlId')) {
      if (!integer(item.controlId) || !item.controlId || controlIds.has(item.controlId)) throw new FormError('transport');
      controlIds.add(item.controlId);
    }
    if (group) {
      if (!['group', 'pages', 'page'].includes(item.layoutKind) || !['vertical', 'horizontal'].includes(item.orientation) ||
          typeof item.showTitle !== 'boolean' || item.layoutKind === 'pages' && (item.orientation !== 'vertical' || !item.showTitle))
        throw new FormError('transport');
    } else if (table) {
      if (!integer(item.tableId) || !item.tableId || !Array.isArray(item.columns) || !item.columns.length ||
          !Array.isArray(item.rows))
        throw new FormError('transport');
      const columns = new Set(), rows = new Set();
      for (const column of item.columns) {
        const shape = ['name', 'title', 'type', 'readOnly'];
        if (record(column) && Object.hasOwn(column, 'editor')) shape.push('editor');
        if (!keys(column, shape) || !validText(column.name) || !column.name.length ||
            columns.has(column.name) || !validText(column.title) || !['String', 'Number', 'Boolean', 'Date', 'FormCatalogRef', 'FormEnumRef'].includes(column.type) ||
            typeof column.readOnly !== 'boolean') throw new FormError('transport');
        if (Object.hasOwn(column, 'editor')) validateEditor(column.editor, column.type);
        columns.add(column.name);
      }
      for (const row of item.rows) {
        if (!keys(row, ['id', 'values']) || !Number.isSafeInteger(row.id) || row.id < 1 || rows.has(row.id) ||
            !Array.isArray(row.values) || row.values.length !== item.columns.length) throw new FormError('transport');
        rows.add(row.id);
        row.values.forEach((value, index) => {
          validateScalar(value);
          if (!['Null', 'Undefined', item.columns[index].type].includes(value.type)) throw new FormError('transport');
          if (Object.hasOwn(item.columns[index], 'editor')) validateEditor(item.columns[index].editor, item.columns[index].type, value);
        });
      }
      if (item.currentRow !== null && (!Number.isSafeInteger(item.currentRow) || !rows.has(item.currentRow))) throw new FormError('transport');
      if (tables.has(item.tableId)) throw new FormError('transport');
      tables.set(item.tableId, true);
    } else if (item.kind === 'decoration') {
      if (!item.readOnly) throw new FormError('transport');
    } else {
      if (!['input', 'checkbox', 'label'].includes(item.view)) throw new FormError('transport');
      if (item.kind === 'button') { if (item.value !== null) throw new FormError('transport'); }
      else {
        validateScalar(item.value);
        if (Object.hasOwn(item, 'editor')) validateEditor(item.editor, item.value.type, item.value);
        if (item.view === 'checkbox' && item.value.type !== 'Boolean') throw new FormError('transport');
      }
    }
  }
  const nested = state.items.some(item => item.kind === 'group');
  const ancestors = new Map(), pageCounts = new Map();
  for (const item of state.items) {
    if (!nested) { if (Object.hasOwn(item, 'parent')) throw new FormError('transport'); continue; }
    if (!Object.hasOwn(item, 'parent') || !validText(item.parent)) throw new FormError('transport');
    const parent = ancestors.get(item.parent);
    if (item.parent && (!parent || parent.kind !== 'group') ||
        (item.layoutKind === 'page') !== (parent?.layoutKind === 'pages')) throw new FormError('transport');
    if (parent && (!parent.visible && item.visible || !parent.enabled && item.enabled || parent.readOnly && !item.readOnly))
      throw new FormError('transport');
    if (item.layoutKind === 'pages') pageCounts.set(item.name, 0);
    if (item.layoutKind === 'page') pageCounts.set(item.parent, pageCounts.get(item.parent) + 1);
    ancestors.set(item.name, item);
  }
  if ([...pageCounts.values()].some(count => count === 0)) throw new FormError('transport');
  if ((state.discardCommands || []).some(name => !state.items.some(item => item.name === name && item.kind === 'button')))
    throw new FormError('transport');
  if (new TextEncoder().encode(JSON.stringify(state)).length > LIMITS.bytes) throw new FormError('transport');
  return state;
}
function scalarText(value, editor) {
  validateScalar(value);
  if (['FormCatalogRef', 'FormEnumRef'].includes(value.type)) return value.text;
  if (value.type === 'Boolean') return value.value ? 'Yes' : 'No';
  if (value.type === 'Date') return editor?.kind === 'date' && dateFits(value, editor) ? dateText(value, editor) : value.ticks;
  if (value.type === 'Undefined') return 'Undefined';
  if (value.type === 'Null') return 'Null';
  return value.value;
}
function editable(item) {
  return item?.kind === 'field' && item.visible && item.enabled && !item.readOnly && item.view !== 'label' &&
    (['String', 'Number', 'Boolean'].includes(item.value.type) || item.value.type === 'Date' && item.editor?.kind === 'date' && dateFits(item.value, item.editor));
}
function inputHint(item) {
  const type = item.value.type, editor = item.editor;
  if (type === 'FormEnumRef') return 'Enumeration · choose a declared value; no text editing';
  if (type === 'FormCatalogRef') return 'Catalog reference · choose an existing record; no text editing';
  if (type === 'Date') {
    if (!editor || !dateFits(item.value, editor)) return 'Exact date ticks · read-only · no timezone conversion';
    return (editor.parts === 'date' ? 'YYYY-MM-DD' : editor.parts === 'time' ? 'HH:mm:ss' : 'YYYY-MM-DDTHH:mm:ss') +
      ' · whole seconds · blank = empty date · no timezone conversion' + (!editable(item) ? ' · Read-only' : '');
  }
  if (['Null', 'Undefined'].includes(type)) return 'Typed empty value · read-only';
  if (!editable(item)) return 'Read-only';
  if (type === 'Number') return 'Exact decimal · use a decimal point (.)' + (editor ?
    (editor.digits ? ' · ' + editor.digits + ' digits, ' + editor.scale + ' decimal places' : ' · unqualified precision') +
    (editor.nonnegative ? ' · nonnegative' : '') + ' · no rounding or clamping' : '');
  if (type === 'String' && editor?.length) return 'Up to ' + editor.length + ' UTF-16 units' +
    (editor.fixed ? ' · host pads with spaces' : '') + ' · no truncation';
  return type === 'Boolean' ? '' : 'Applied when you leave the field or run a command';
}
/** A bounded cell uses exactly the same scalar input rules as an ordinary field. */
function tableCell(item, rowId, columnName) {
  if (item?.kind !== 'table') return null;
  const index = item.columns.findIndex(column => column.name === columnName);
  const row = item.rows.find(row => row.id === rowId), column = item.columns[index];
  return !row || !column ? null : {kind: 'field', visible: item.visible, enabled: item.enabled,
    readOnly: item.readOnly || column.readOnly, view: 'input', value: row.values[index],
    ...(Object.hasOwn(column, 'editor') ? {editor: column.editor} : {})};
}
function typedInput(item, input) {
  if (!editable(item)) throw new FormError('unavailable');
  if (item.value.type === 'Boolean') {
    if (typeof input !== 'boolean') throw new FormError('invalid_input');
    return {type: 'Boolean', value: input};
  }
  if (item.value.type === 'Date') return dateInput(input, item.editor);
  if (item.value.type === 'Number') {
    const value = decimalText(input);
    if (item.editor && !numberFits(value, item.editor)) throw new FormError('invalid_input');
    return {type: 'Number', value};
  }
  if (!validText(input) || item.editor?.length && input.length > item.editor.length) throw new FormError('invalid_input');
  return {type: 'String', value: input};
}
function scalarEqual(left, right) {
  if (['FormCatalogRef', 'FormEnumRef'].includes(left?.type) || ['FormCatalogRef', 'FormEnumRef'].includes(right?.type))
    return Boolean(left && right && left.type === right.type && left.scope === right.scope &&
      left.target === right.target && left.key === right.key);
  return Boolean(left && right && left.type === right.type && left.value === right.value && left.ticks === right.ticks);
}
function validateEditValue(item, value) {
  validateScalar(value);
  if (value.type !== item.value.type || value.type === 'Date' && !dateFits(value, item.editor) ||
      value.type === 'Number' && item.editor && !numberFits(value.value, item.editor) ||
      value.type === 'String' && item.editor?.length && value.value.length > item.editor.length)
    throw new FormError('invalid_input');
}
class FormClient {
  constructor(exchange) {
    this.exchange = exchange; this.id = 0; this.snapshot = null; this.busy = false;
    this.transportFailed = false; this.outcomeUnknown = false; this.exhausted = false;
  }
  get locked() {
    return this.transportFailed || this.outcomeUnknown || this.exhausted || !this.snapshot ||
      this.snapshot.kind === 'closed' || this.snapshot.lifecycle !== 'open';
  }
  async request(method, params) {
    if (this.busy) throw new FormError('busy');
    if (this.exhausted || this.id >= LIMITS.counter) { this.exhausted = true; throw new FormError('request_limit'); }
    this.busy = true;
    const id = ++this.id;
    try {
      let reply;
      try {
        reply = await this.exchange({jsonrpc: '2.0', id, method, params});
      } catch (error) {
        if (error?.preDispatch === true) throw error;
        this.transportFailed = true; throw new FormError('transport');
      }
      return this.adopt(reply, id);
    } finally { this.busy = false; }
  }
  /** Adopt a host reference result without fabricating a form event or consuming its request ID. */
  adopt(reply, expectedId = 1) {
    try {
      if (!keys(reply, ['jsonrpc', 'id', 'result']) || reply.jsonrpc !== '2.0' || reply.id !== expectedId ||
          !keys(reply.result, ['protocol', 'state', 'error']) || reply.result.protocol !== PROTOCOL ||
          !(reply.result.error === null || ['invalid_request', 'stale_revision', 'event_failed', 'closed',
            'outcome_unknown', 'busy', 'request_limit', 'reference_refused'].includes(reply.result.error))) throw new FormError('transport');
      validateSnapshot(reply.result.state);
      if (this.snapshot && reply.result.state.revision < this.snapshot.revision) throw new FormError('transport');
    } catch { this.transportFailed = true; throw new FormError('transport'); }
    // Authoritative failures can contain completed effects, including presentation changes.
    this.snapshot = reply.result.state; this.transportFailed = false;
    this.outcomeUnknown ||= this.snapshot.uncertain || reply.result.error === 'outcome_unknown';
    this.exhausted ||= reply.result.error === 'request_limit';
    if (reply.result.error !== null) throw new FormError(reply.result.error);
    return this.snapshot;
  }
  hello() { return this.request('form.hello', {protocol: PROTOCOL}); }
  resync() { return this.request('form.snapshot', {}); }
  event(event, values = {}) {
    if (this.busy) throw new FormError('busy');
    if (this.locked) throw new FormError(this.outcomeUnknown ? 'outcome_unknown' : this.transportFailed ? 'transport' : this.exhausted ? 'request_limit' : 'closed');
    const params = {event, revision: this.snapshot.revision};
    if (event === 'close') {
      if (!keys(values, [])) throw new FormError('invalid_input');
    } else if (event === 'change' || event === 'command') {
      if (!keys(values, event === 'change' ? ['control', 'value'] : ['control'])) throw new FormError('invalid_input');
      const item = this.snapshot.items.find(candidate => candidate.name === values.control);
      if (!item || !item.visible || !item.enabled || item.readOnly ||
          (event === 'change' ? !editable(item) : item.kind !== 'button')) throw new FormError('unavailable');
      params.control = item.name;
      if (event === 'change') {
        validateEditValue(item, values.value);
        params.value = values.value;
      }
    } else if (event === 'cell' || event === 'select') {
      if (!keys(values, event === 'cell' ? ['control', 'row', 'column', 'value'] : ['control', 'row']))
        throw new FormError('invalid_input');
      const item = this.snapshot.items.find(candidate => candidate.name === values.control);
      if (item?.kind !== 'table' || !item.visible || !item.enabled || event === 'cell' && item.readOnly) throw new FormError('unavailable');
      if (values.row !== null && (!Number.isSafeInteger(values.row) || values.row < 1 || !item.rows.some(row => row.id === values.row)))
        throw new FormError('invalid_input');
      params.control = item.name; params.row = values.row;
      if (event === 'cell') {
        const cell = tableCell(item, values.row, values.column);
        if (!editable(cell)) throw new FormError('unavailable');
        validateEditValue(cell, values.value);
        params.column = values.column; params.value = values.value;
      }
    } else throw new FormError('invalid_input');
    return this.request('form.event', params);
  }
}
async function readBoundedJSON(response) {
  if (!response.ok || !response.body?.getReader ||
      !/^application\/x-ndjson(?:;\s*charset=utf-8)?$/i.test(response.headers.get('content-type') || '')) throw new FormError('transport');
  const reader = response.body.getReader(); const chunks = []; let size = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read(); if (done) break;
      size += value.byteLength;
      if (size > LIMITS.bytes) throw new FormError('transport');
      chunks.push(value);
    }
  } catch (error) { try { await reader.cancel(); } catch { /* The connection may already be closed. */ } throw error; }
  finally { reader.releaseLock(); }
  const bytes = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  const text = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
  if (!text.endsWith('\n') || text.slice(0, -1).includes('\n')) throw new FormError('transport');
  return JSON.parse(text);
}
function createTransport(fetcher, token, timeout = 35000) {
  return async request => {
    if (typeof token !== 'string' || !/^[A-Za-z0-9_-]{32,128}$/.test(token)) throw new FormError('session_missing');
    const body = JSON.stringify(request) + '\n';
    if (new TextEncoder().encode(body).length > LIMITS.bytes) throw new FormError('invalid_input');
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    try {
      return await readBoundedJSON(await fetcher('/rpc', {method: 'POST', cache: 'no-store', credentials: 'omit',
        mode: 'same-origin', redirect: 'error', referrerPolicy: 'no-referrer', signal: controller.signal,
        headers: {'Content-Type': 'application/x-ndjson', 'X-Yadinassi-Session': token}, body}));
    } finally { clearTimeout(timer); }
  };
}
function takeSessionCapability(location, history) {
  const params = new URLSearchParams(location.hash.slice(1));
  if (location.hash) history.replaceState(null, '', location.pathname);
  const values = params.getAll('session');
  return values.length === 1 && /^[A-Za-z0-9_-]{32,128}$/.test(values[0]) ? values[0] : null;
}

return {PROTOCOL, LIMITS, ERROR_MESSAGES, FormError, decimalText, validateScalar, validateSnapshot, scalarText, editable, inputHint, tableCell, typedInput, scalarEqual, FormClient, readBoundedJSON, createTransport, takeSessionCapability};
})();
const __browserAttachment = (() => {
const {createTransport, readBoundedJSON} = __formClient;

const BROWSER_PROTOCOL = 'yadinassi-browser-attachment/1';
const RESUME_KEY = 'yadinassi.browser.resume/1';
const tokenText = value => typeof value === 'string' && /^[A-Za-z0-9_-]{32,128}$/.test(value);
const objectKeys = (value, names) => value && typeof value === 'object' && !Array.isArray(value) &&
  Object.keys(value).length === names.length && names.every(name => Object.hasOwn(value, name));
const safeCounter = value => Number.isSafeInteger(value) && value >= 0;
const refusalCodes = ['not_writer', 'stale_generation', 'busy', 'outcome_unknown', 'unauthorized', 'closed', 'capacity', 'invalid_message'];
const messages = {
  not_writer: 'This application is controlled in another tab. Take control here to continue.',
  stale_generation: 'Control changed. Check the current tab ownership before continuing.',
  busy: 'The host is completing another request. Check ownership again after it finishes.',
  outcome_unknown: 'A previous request has an unknown outcome. Editing remains locked; no action will be repeated.',
  unauthorized: 'This connection link has expired. Reopen the complete URL printed by the launcher.',
  closed: 'This application session is closed. Start the launcher again to open it.',
  capacity: 'Too many browser attachments. Restart the launcher after resolving any pending edits.',
  invalid_message: 'The browser connection was rejected. Reopen the complete launcher URL.',
  connection: 'Cannot verify the connection. Pending input stays in this page; check the connection before continuing.',
};
class AttachmentRefusal extends Error {
  constructor(code) { super(messages[code] || messages.connection); this.name = 'AttachmentRefusal'; this.code = code; this.preDispatch = true; }
}
function documentInstance(environment = globalThis) {
  const bytes = new Uint8Array(16);
  (environment.crypto || globalThis.crypto).getRandomValues(bytes);
  return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
}
function readBrowserLaunch(environment) {
  const params = new URLSearchParams(environment.location.hash.slice(1));
  const values = params.getAll('session');
  const launcher = values.length === 1 && tokenText(values[0]) ? values[0] : null;
  const requested = params.getAll('attachment').length === 1 && params.get('attachment') === '1';
  if (environment.location.hash) environment.history.replaceState(null, '', environment.location.pathname);
  let resume = null;
  // A full legacy launch URL explicitly selects its legacy protocol, even if
  // this origin previously had an attachment. Never persist the launcher key.
  if (!launcher || requested) {
    try { const stored = environment.sessionStorage.getItem(RESUME_KEY); if (tokenText(stored)) resume = stored; } catch { /* Storage can be unavailable. */ }
  }
  return {enabled: requested || !launcher && Boolean(resume), launcher, resume};
}
function validateStatus(value, issued, previous) {
  const keys = ['protocol', 'attachment', 'role', 'generation', 'leaseSeconds', 'graceSeconds', 'recovery', 'closed'];
  if (issued) keys.push('credential', 'resume');
  if (!objectKeys(value, keys) || value.protocol !== BROWSER_PROTOCOL ||
      typeof value.attachment !== 'string' || !/^attachment-[1-9][0-9]{0,5}$/.test(value.attachment) ||
      !['writer', 'observer'].includes(value.role) || !safeCounter(value.generation) ||
      !Number.isInteger(value.leaseSeconds) || value.leaseSeconds < 10 || value.leaseSeconds > 3600 ||
      !Number.isInteger(value.graceSeconds) || value.graceSeconds < 1 || value.graceSeconds > 3600 ||
      typeof value.recovery !== 'boolean' || typeof value.closed !== 'boolean' ||
      issued && (!tokenText(value.credential) || !tokenText(value.resume)) ||
      previous && (value.attachment !== previous.attachment || value.generation < previous.generation)) throw Error('Invalid attachment response');
  return value;
}
function readOnlyRPC(request) {
  if (['demo.hello','demo.snapshot'].includes(request.method))
    return objectKeys(request.params,['protocol']) && request.params.protocol === 'yadinassi-main-demo/1';
  if (request.method === 'demo.dispatch') {
    const params=request.params,nested=params?.request;
    if (!objectKeys(params,['epoch','request']) || typeof params.epoch !== 'string' || !/^[0-9a-f]{32}$/.test(params.epoch) ||
        !objectKeys(nested,['jsonrpc','id','method','params']) || nested.jsonrpc !== '2.0' || !Number.isSafeInteger(nested.id) || nested.id < 1) return false;
    if (['editor.hello','editor.snapshot','application.hello','application.snapshot'].includes(nested.method)) return true;
    return nested.method === 'application.form' && ['form.hello','form.snapshot'].includes(nested.params?.request?.method);
  }
  if (['form.hello', 'form.snapshot', 'editor.hello', 'editor.snapshot', 'workspace.hello', 'application.hello'].includes(request.method)) return true;
  return ['workspace.form', 'application.form'].includes(request.method) &&
    ['form.hello', 'form.snapshot'].includes(request.params?.request?.method);
}
async function attachmentJSON(response) {
  if (response.ok) return readBoundedJSON(response);
  if ([403, 409].includes(response.status)) {
    // Decode only the closed, fixed pre-dispatch refusal envelope. A generic
    // HTTP failure remains an unknown business outcome, never a retry signal.
    const value = await readBoundedJSON({ok: true, body: response.body, headers: response.headers});
    if (objectKeys(value, ['protocol', 'error']) && value.protocol === BROWSER_PROTOCOL && refusalCodes.includes(value.error))
      throw new AttachmentRefusal(value.error);
  }
  throw Error('Connection unavailable');
}
class BrowserAttachment {
  constructor(environment, launch, changed = () => {}) {
    this.environment = environment; this.instance = documentInstance(environment); this.bootstrap = launch.launcher || launch.resume;
    this.changed = changed; this.info = null; this.credential = null; this.paused = true; this.suspended = false;
    this.busy = false; this.rpcActive = 0; this.businessUnknown = false; this.message = ''; this.timer = null;
    this.pending = () => false; this.uncertain = () => false; this.reconcile = async () => {};
    this.reconciling = false; this.commandTail = Promise.resolve(); this.hiddenEpoch = 0; this.heartbeatPending = false;
    this.hide = () => this.detach();
    this.show = () => { this.suspended = false; this.paused = true; this.changed(); this.check().catch(() => {}); };
    environment.addEventListener('pagehide', this.hide); environment.addEventListener('pageshow', this.show);
  }
  get writable() { return Boolean(this.info?.role === 'writer' && !this.info.closed && !this.paused && !this.suspended && !this.businessUnknown && !this.uncertain()); }
  get pendingState() { return Boolean(this.pending() || this.rpcActive || this.businessUnknown || this.uncertain()); }
  async post(path, body, key, headers = {}, keepalive = false) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 35000);
    try {
      return await attachmentJSON(await this.environment.fetch(path, {method: 'POST', cache: 'no-store', credentials: 'omit',
        mode: 'same-origin', redirect: 'error', referrerPolicy: 'no-referrer', keepalive, signal: controller.signal,
        headers: {'Content-Type': 'application/x-ndjson', 'X-Yadinassi-Session': key, ...headers}, body: JSON.stringify(body) + '\n'}));
    } finally { clearTimeout(timer); }
  }
  adopt(value, issued = false) {
    validateStatus(value, issued, this.info);
    if (this.info && (value.generation !== this.info.generation || value.role !== this.info.role)) this.paused = true;
    if (issued) {
      this.credential = value.credential;
      try { this.environment.sessionStorage.setItem(RESUME_KEY, value.resume); } catch { /* Reopen launcher after reload if unavailable. */ }
      this.bootstrap = value.resume;
    }
    const {credential, resume, ...publicStatus} = value; this.info = publicStatus;
    if (value.role !== 'writer' || value.closed) this.paused = true;
    this.changed();
  }
  fail(error) {
    this.paused = true; this.message = error instanceof AttachmentRefusal ? error.message : messages.connection;
    if (error?.code === 'unauthorized' || error?.code === 'closed') {
      this.stopHeartbeat();
      try { this.environment.sessionStorage.removeItem(RESUME_KEY); } catch { /* No storage dependency. */ }
    }
    if (error?.code === 'outcome_unknown') this.businessUnknown = true;
    this.changed();
  }
  async attach() {
    if (!tokenText(this.bootstrap)) { this.fail(new AttachmentRefusal('unauthorized')); return false; }
    if (this.busy) return false;
    this.busy = true; this.message = ''; this.changed();
    try {
      const result = await this.post('/attachment', {action: 'attach', instance: this.instance}, this.bootstrap);
      this.adopt(result, true); this.startHeartbeat(); await this.synchronize(); return true;
    } catch (error) { this.fail(error); return false; }
    finally { this.busy = false; this.changed(); }
  }
  command(action, keepalive = false) {
    const operation = async () => {
      if (!this.info || !this.credential) throw new AttachmentRefusal('unauthorized');
      const result = await this.post('/attachment', {action, generation: this.info.generation, pending: this.pendingState}, this.credential,
        {'X-Yadinassi-Attachment': this.info.attachment}, keepalive);
      this.adopt(result); return result;
    };
    // Detach must start inside pagehide, not wait behind a paused promise chain.
    if (keepalive) return operation();
    const result = this.commandTail.then(operation);
    this.commandTail = result.catch(() => {}); return result;
  }
  async synchronize() {
    if (this.info?.role !== 'writer' || this.info.closed || this.suspended || this.businessUnknown || this.uncertain()) return;
    const epoch = this.hiddenEpoch;
    this.paused = true; this.reconciling = true; this.changed();
    try { await this.reconcile(); if (epoch === this.hiddenEpoch && !this.suspended) { this.paused = false; this.message = ''; } }
    finally { this.reconciling = false; this.changed(); }
  }
  async check() {
    if (this.busy || this.suspended) return false;
    if (!this.info) return this.attach();
    this.busy = true; this.paused = true; this.message = ''; this.changed();
    try { await this.command('status'); this.startHeartbeat(); await this.synchronize(); return true; }
    catch (error) { this.fail(error); return false; }
    finally { this.busy = false; this.changed(); }
  }
  async takeover() {
    if (this.busy || this.suspended || this.businessUnknown || this.uncertain()) return false;
    this.busy = true; this.paused = true; this.message = ''; this.changed();
    try { await this.command('takeover'); this.startHeartbeat(); await this.synchronize(); return true; }
    catch (error) { this.fail(error); return false; }
    finally { this.busy = false; this.changed(); }
  }
  startHeartbeat() {
    if (this.timer !== null || this.suspended || this.info?.closed) return;
    const schedule = this.environment.setInterval?.bind(this.environment) || setInterval;
    this.timer = schedule(() => {
      if (this.busy || this.suspended || this.heartbeatPending) return;
      this.heartbeatPending = true;
      this.command('heartbeat').catch(error => { if (error?.code !== 'busy') this.fail(error); }).finally(() => { this.heartbeatPending = false; });
    }, 15000);
    this.timer?.unref?.();
  }
  stopHeartbeat() {
    if (this.timer !== null) (this.environment.clearInterval?.bind(this.environment) || clearInterval)(this.timer);
    this.timer = null;
  }
  detach() {
    this.hiddenEpoch++; this.paused = true; this.suspended = true; this.stopHeartbeat(); this.changed();
    if (!this.info) return Promise.resolve();
    return this.command('detach', true).catch(() => {}); // Advisory only; never Save, Discard or Close.
  }
  dispose() { this.stopHeartbeat(); this.environment.removeEventListener?.('pagehide', this.hide); this.environment.removeEventListener?.('pageshow', this.show); }
  async inspectDemo(callback) {
    if (typeof callback !== 'function' || this.demoInspection || this.busy || this.rpcActive || this.suspended || this.info?.closed || this.info?.role !== 'writer') throw new AttachmentRefusal('not_writer');
    const pin={attachment:this.info.attachment,generation:this.info.generation};
    const current=()=>this.info?.role==='writer'&&!this.info.closed&&!this.suspended&&this.info.attachment===pin.attachment&&this.info.generation===pin.generation;
    this.demoInspection={current,snapshot:null,epoch:null};
    try {
      const result=await callback();
      const observed=this.demoInspection.snapshot;
      if (!current()) throw new AttachmentRefusal('not_writer');
      if (objectKeys(result,['protocol','epoch','ready']) && result.protocol==='yadinassi-main-demo/1' && result.ready===true &&
          observed?.kind==='main-demo' && observed.uncertain===false && observed.epoch===result.epoch &&
          this.demoInspection.epoch===result.epoch && !this.rpcActive) {
        this.businessUnknown=false;this.paused=false;this.message='';
      }
      return result;
    } finally { this.demoInspection=null;this.changed(); }
  }
  async exchange(request) {
    if (this.demoInspection && (!this.demoInspection.current() || !['demo.hello','demo.snapshot','demo.dispatch'].includes(request.method) || !readOnlyRPC(request))) throw new AttachmentRefusal('not_writer');
    if (!this.demoInspection && !this.writable && !(this.reconciling && this.info?.role === 'writer' && !this.suspended && readOnlyRPC(request))) throw new AttachmentRefusal('not_writer');
    this.rpcActive++;
    try {
      const result = await this.post('/rpc', request, this.credential, {'X-Yadinassi-Attachment': this.info.attachment, 'X-Yadinassi-Generation': String(this.info.generation)});
      if (this.demoInspection) {
        if (!this.demoInspection.current()) throw new AttachmentRefusal('not_writer');
        const state=result?.result?.state;
        if (request.method==='demo.snapshot' && result?.result?.protocol==='yadinassi-main-demo/1' && result.result.error===null) this.demoInspection.snapshot=state;
        if (request.method==='demo.dispatch' && result?.result?.protocol==='yadinassi-main-demo/1' && result.result.error===null && state?.epoch===request.params.epoch &&
            objectKeys(result.result.payload,['jsonrpc','id','result']) && result.result.payload.jsonrpc==='2.0' && result.result.payload.id===request.params.request.id) this.demoInspection.epoch=state.epoch;
      }
      if (result?.result?.state?.kind === 'closed') { this.info = {...this.info, closed: true}; this.paused = true; this.stopHeartbeat(); this.changed(); }
      return result;
    } catch (error) {
      if (!(error instanceof AttachmentRefusal)) this.businessUnknown = true;
      this.fail(error); throw error;
    } finally { this.rpcActive--; }
  }
}
/** Shared ownership boundary. Legacy and test-injected exchanges remain separate. */
function createBrowserHost(environment, root) {
  const launch = readBrowserLaunch(environment);
  if (!launch.enabled) return {enabled: false, content: root, instance: documentInstance(environment),
    transport: createTransport(environment.fetch.bind(environment), launch.launcher), launcher: launch.launcher,
    start: async callback => { try { return await callback(); } catch { return false; } }, setPending() {}, setInspectionAllowed() {}, notify() {}};
  const document = environment.document, banner = document.createElement('section'), description = document.createElement('p'),
    detail = document.createElement('p'), actions = document.createElement('div'), takeover = document.createElement('button'),
    check = document.createElement('button'), content = document.createElement('div');
  banner.className = 'browser-ownership'; banner.setAttribute('aria-label', 'Browser tab ownership');
  description.setAttribute('role', 'status'); description.setAttribute('aria-live', 'polite');
  takeover.type = check.type = 'button'; takeover.textContent = 'Take control'; check.textContent = 'Check connection';
  actions.append(takeover, check); banner.append(description, detail, actions); root.replaceChildren(banner, content);
  let inspectionAllowed = () => false, inspectionWriter = null;
  const attachment = new BrowserAttachment(environment, launch, () => paint());
  function paint() {
    const writable = attachment.writable;
    if (writable) inspectionWriter = {attachment: attachment.info.attachment, generation: attachment.info.generation};
    else if (attachment.suspended || attachment.info?.role !== 'writer' || attachment.info?.closed ||
        attachment.info?.attachment !== inspectionWriter?.attachment || attachment.info?.generation !== inspectionWriter?.generation) inspectionWriter = null;
    // DOM inspection is not writer authority. Opt-in only after the consumer
    // has locked all business controls; the transport gate remains unchanged.
    let inspection = false;
    try {
      inspection = !writable && Boolean(inspectionWriter) && attachment.info?.role === 'writer' && !attachment.info.closed &&
        !attachment.suspended && !attachment.reconciling && !attachment.busy && !attachment.rpcActive &&
        (attachment.businessUnknown || attachment.uncertain()) && inspectionAllowed() === true;
    } catch { inspection = false; }
    content.inert = !(writable || inspection); content.setAttribute('aria-disabled', String(!(writable || inspection)));
    content.dataset.inspection = String(inspection);
    banner.dataset.role = attachment.info?.role || 'connecting';
    banner.dataset.healthy = String(writable && !attachment.pendingState && !attachment.info?.recovery && !attachment.businessUnknown && !attachment.uncertain());
    description.textContent = attachment.info?.closed ? messages.closed : attachment.businessUnknown || attachment.uncertain() ? messages.outcome_unknown
      : attachment.message || (writable ? 'You control this application in this tab.' : attachment.info?.role === 'observer'
        ? 'Another tab may control this application. Take control here to edit.' : 'Checking tab ownership before editing…');
    detail.textContent = attachment.pendingState || attachment.info?.recovery
      ? 'Pending changes or a recovery state need attention. Unsubmitted input is kept only in its original page; it is not restored in another tab.'
      : 'Closing the last tab allows the host to stop after a grace period when it is safe. Refresh does not repeat an action.';
    takeover.hidden = !attachment.info || attachment.info.closed || writable;
    takeover.disabled = attachment.busy || attachment.suspended || attachment.businessUnknown || attachment.uncertain();
    check.disabled = attachment.busy || attachment.suspended || Boolean(attachment.info?.closed);
  }
  takeover.addEventListener('click', () => attachment.takeover()); check.addEventListener('click', () => attachment.check());
  paint();
  return {enabled: true, inspect:callback=>attachment.inspectDemo(callback), content, instance: attachment.instance, attachment, transport: request => attachment.exchange(request),
    setPending(pending, uncertain = () => false) { attachment.pending = pending; attachment.uncertain = uncertain; paint(); },
    setInspectionAllowed(predicate) { inspectionAllowed = typeof predicate === 'function' ? predicate : () => false; paint(); }, notify: paint,
    start(callback) { attachment.reconcile = callback; return attachment.attach(); }};
}

return {BROWSER_PROTOCOL, RESUME_KEY, AttachmentRefusal, documentInstance, readBrowserLaunch, BrowserAttachment, createBrowserHost};
})();
const __formView = (() => {
const {FormError, editable, tableCell, scalarText, inputHint, typedInput, scalarEqual, LIMITS} = __formClient;

// DOM identity belongs to a retained view, never to a host control or table ID.
// BigInt keeps allocation monotonic without wrapping or reusing retired prefixes.
let viewSerial = 0n;

/** Keyed, text-only DOM renderer. The host can name controls but cannot supply HTML. */
function createFormView(document, root, handlers) {
  const idPrefix = 'form-view-' + ++viewSerial + '-';
  const element = (tag, className = '', text = '') => {
    const node = document.createElement(tag); node.className = className; node.textContent = text; return node;
  };
  const main = element('main', 'workspace');
  const header = element('header', 'page-header');
  const heading = element('div', 'heading');
  const brand = element('span', 'brand', 'YADINASSI / FORM');
  const title = element('h1', '', 'Local form');
  const subtitle = element('p', 'subtitle', 'Runtime-owned state · exact values · local connection');
  heading.append(brand, title, subtitle);
  const headerActions = element('div', 'header-actions');
  const refresh = element('button', 'quiet', 'Refresh state');
  refresh.type = 'button'; refresh.dataset.formAction = 'refresh';
  refresh.title = 'Read the latest state without repeating an action. Unsubmitted inputs will be replaced.';
  refresh.addEventListener('click', () => handlers.refresh());
  const close = element('button', 'quiet', 'Close form');
  close.type = 'button'; close.dataset.formAction = 'close';
  close.addEventListener('click', () => handlers.action('close'));
  headerActions.append(refresh, close); header.append(heading, headerActions);
  const error = element('section', 'notice error'); error.setAttribute('role', 'alert'); error.hidden = true;
  const lock = element('section', 'notice warning'); lock.setAttribute('role', 'status'); lock.hidden = true;
  const panel = element('section', 'panel'); panel.setAttribute('aria-label', 'Form');
  const panelHeader = element('div', 'panel-header');
  const status = element('span', 'badge'); status.setAttribute('role', 'status');
  const revision = element('span', 'revision'); panelHeader.append(status, revision);
  const empty = element('div', 'empty');
  const fields = element('div', 'fields');
  const messages = element('section', 'messages'); messages.setAttribute('aria-label', 'Form messages');
  messages.setAttribute('aria-live', 'polite'); messages.setAttribute('aria-atomic', 'true');
  const recovered = element('section', 'notice warning'); recovered.setAttribute('aria-label', 'Unsubmitted inputs from earlier state'); recovered.hidden = true;
  const actions = element('div', 'form-actions');
  panel.append(panelHeader, empty, fields, messages, actions);
  const footer = element('footer', 'page-footer', 'Changes are handled by the host. Refresh reads state only and never repeats a command.');
  main.append(header, error, lock, recovered, panel, footer); root.replaceChildren(main);
  const controls = new Map(); const drafts = new Map(), cellDrafts = new Map(), recovery = new Map();
  const remember = (key, label, draft) => { if (draft) recovery.set(key, {label, value: draft.value}); };
  // Snapshot IDs fence replaced controls. Legacy snapshots without IDs still
  // bind to the exact visible type, editor and baseline, never just raw text.
  const binding = item => JSON.stringify([item.value.type, item.controlId ?? null, item.view,
    item.editor ? Object.keys(item.editor).sort().map(key => [key, item.editor[key]]) : null]);
  const draftFor = (item, value) => ({value, base: {...item.value}, binding: binding(item)});
  const matches = (item, draft) => editable(item) && draft.binding === binding(item) && scalarEqual(item.value, draft.base);
  let current = null, isBusy = false, focusMemory = null, actionPointer = false, lastModel = null;
  const pageSelections = new Map(), pageFocus = new Map();
  let serial = 0;
  const sameValue = (item, input) => item.value.type === 'Boolean' ? item.value.value === input : scalarText(item.value, item.editor) === input;
  const captureFocus = () => {
    const node = document.activeElement;
    if (!node || !root.contains(node)) return null;
    return {node, start: node.selectionStart, end: node.selectionEnd, direction: node.selectionDirection};
  };
  const restoreFocus = saved => {
    if (!saved || !root.contains(saved.node) || saved.node.disabled || saved.node.hidden ||
        saved.node.closest('[hidden]')) return;
    const active = document.activeElement;
    if (active && active !== document.body && active !== saved.node) return;
    saved.node.focus({preventScroll: true});
    if (typeof saved.start === 'number' && saved.node.setSelectionRange) {
      const length = saved.node.value.length;
      saved.node.setSelectionRange(Math.min(saved.start, length), Math.min(saved.end, length), saved.direction || 'none');
    }
  };
  main.addEventListener('pointerdown', event => { actionPointer = Boolean(event.target.closest('[data-form-action]')); });
  const releasePointer = () => { setTimeout(() => { actionPointer = false; }, 0); };
  main.addEventListener('pointerup', releasePointer); main.addEventListener('pointercancel', () => { actionPointer = false; });
  const isDisplayed = item => {
    if (!item || !item.visible) return false;
    let node = item;
    while (node) {
      if (node.layoutKind === 'page' && pageSelections.get(node.parent)?.name !== node.name) return false;
      node = node.parent ? current?.items.find(item => item.name === node.parent) : null;
    }
    return true;
  };
  const available = target => {
    const item = current?.items.find(item => item.name === (typeof target === 'string' ? target : target?.control));
    return Boolean(item && item.kind !== 'group' && item.enabled && isDisplayed(item));
  };
  function reconcilePages() {
    const names = new Set();
    for (const item of current?.items || []) if (item.layoutKind === 'pages') {
      names.add(item.name);
      const pages = current.items.filter(page => page.layoutKind === 'page' && page.parent === item.name && page.visible);
      const old = pageSelections.get(item.name);
      const selected = old?.id === item.controlId && pages.find(page => page.name === old.name && page.enabled);
      const next = selected || pages.find(page => page.enabled) || pages[0];
      pageSelections.set(item.name, {id: item.controlId, name: next?.name || null});
    }
    for (const name of pageSelections.keys()) if (!names.has(name)) pageSelections.delete(name);
    for (const [name, saved] of pageFocus) if (!current?.items.some(item => item.name === name && item.controlId === saved.id)) pageFocus.delete(name);
  }
  function selectPage(name, keyboard = false) {
    const page = controls.get(name), pages = controls.get(page?.item.parent);
    if (!page?.tab || page.tab.disabled || isBusy || !isDisplayed(pages?.item)) return;
    const old = pageSelections.get(pages.item.name)?.name;
    if (old === name) return;
    const previous = controls.get(old), saved = captureFocus();
    if (previous?.row.contains(saved?.node)) pageFocus.set(old, {...saved, id: previous.item.controlId});
    pageSelections.set(pages.item.name, {id: pages.item.controlId, name});
    render(lastModel);
    page.tab.focus({preventScroll: true});
    const remembered = pageFocus.get(name);
    if (!keyboard && remembered && page.row.contains(remembered.node) && !remembered.node.disabled) {
      remembered.node.focus({preventScroll: true});
      restoreFocus(remembered);
    }
  }
  function makeGroup(item) {
    const row = element('section', 'layout-group'), heading = element('h2', 'group-title'), content = element('div', 'group-content');
    row.id = idPrefix + 'group-' + ++serial;
    heading.id = row.id + '-title'; row.setAttribute('aria-labelledby', heading.id);
    row.append(heading);
    const result = {row, heading, content, item};
    if (item.layoutKind === 'pages') {
      result.tabbar = element('div', 'page-tabs'); result.tabbar.setAttribute('role', 'tablist'); row.append(result.tabbar);
    }
    if (item.layoutKind === 'page') {
      result.tab = element('button', 'page-tab'); result.tab.type = 'button'; result.tab.dataset.formAction = 'page';
      result.tab.id = row.id + '-tab'; result.tab.setAttribute('role', 'tab'); result.tab.setAttribute('aria-controls', row.id);
      row.setAttribute('role', 'tabpanel'); row.setAttribute('aria-labelledby', result.tab.id);
      result.tab.addEventListener('pointerdown', event => {
        // Keep the current editor/selection until the local page switch owns it.
        event.preventDefault();
      });
      result.tab.addEventListener('click', () => { if (controls.get(item.name) === result) selectPage(item.name); });
      result.tab.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key) || result.tab.disabled) return;
        const tabs = [...controls.values()].filter(control => control.item.parent === item.parent && control.tab && !control.tab.hidden && !control.tab.disabled);
        const index = tabs.indexOf(result);
        if (index < 0 || !tabs.length) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
        selectPage(tabs[next].item.name, true); tabs[next].tab.focus({preventScroll: true});
      });
    }
    row.append(content); return result;
  }
  function renderGroup(control, model, active) {
    const item = control.item;
    control.row.className = 'layout-group layout-' + item.layoutKind;
    control.content.className = 'group-content orientation-' + item.orientation;
    control.heading.textContent = item.title || item.name;
    control.heading.hidden = !item.showTitle || item.layoutKind === 'page';
    if (control.tabbar) control.tabbar.setAttribute('aria-label', item.title || item.name);
    if (control.tab) {
      const parent = controls.get(item.parent);
      const selected = pageSelections.get(item.parent)?.name === item.name;
      control.tab.textContent = item.title || item.name; control.tab.hidden = !item.visible;
      control.tab.setAttribute('aria-selected', String(selected)); control.tab.tabIndex = selected ? 0 : -1;
      control.tab.disabled = model.paused || model.busy || !active || !item.enabled || !isDisplayed(parent?.item);
      const index = current.items.filter(page => page.parent === item.parent && page.layoutKind === 'page').findIndex(page => page.name === item.name);
      if (parent.tabbar.children[index] !== control.tab) parent.tabbar.insertBefore(control.tab, parent.tabbar.children[index] || null);
      control.row.hidden = !selected || !item.visible || current.kind === 'closed';
    }
  }
  function referenceActions(parent, locator) {
    if (!handlers.reference) return null;
    const group = element('span', 'reference-actions');
    const choose = element('button', 'quiet', 'Choose'), clear = element('button', 'quiet', 'Clear');
    for (const [node, action] of [[choose, 'begin'], [clear, 'clear']]) {
      node.type = 'button'; node.dataset.formAction = 'reference';
      node.addEventListener('click', () => { if (!node.disabled) handlers.reference({action, ...locator}); });
    }
    group.append(choose, clear); parent.append(group); return {group, choose, clear};
  }
  function paintReference(actions, field, label, disabled) {
    if (!actions) return;
    const reference = ['FormCatalogRef', 'FormEnumRef'].includes(field?.value?.type); actions.group.hidden = !reference;
    const unavailable = disabled || !reference || !field.visible || !field.enabled || field.readOnly || field.view === 'label';
    actions.choose.disabled = unavailable; actions.clear.disabled = unavailable || field.value.key === null;
    actions.choose.setAttribute('aria-label', 'Choose ' + label); actions.clear.setAttribute('aria-label', 'Clear ' + label);
  }
  function makeControl(item) {
    const row = element(item.kind === 'button' || ['FormCatalogRef', 'FormEnumRef'].includes(item.value?.type) ? 'div' : 'label', item.kind === 'button' ? 'command' : 'field');
    const caption = element('span', 'field-title');
    const input = element(item.kind === 'button' ? 'button' : 'input');
    const hint = element('small', 'field-hint');
    const id = idPrefix + 'control-' + ++serial;
    input.id = id;
    if (item.kind === 'button') {
      input.type = 'button'; input.dataset.formAction = 'command'; input.className = 'primary';
      input.addEventListener('click', () => { if (controls.get(item.name)?.input === input && !input.disabled && available(item.name)) handlers.action('command', item.name); });
      row.append(input);
    } else {
      row.htmlFor = id; hint.id = id + '-hint'; input.setAttribute('aria-describedby', hint.id);
      input.type = item.value.type === 'Boolean' ? 'checkbox' : 'text';
      // A checkbox activation, including its label, owns the preceding blur.
      // Its change intent flushes all pending fields before applying the toggle.
      if (input.type === 'checkbox') row.dataset.formAction = input.dataset.formAction = 'toggle';
      input.autocomplete = 'off'; input.spellcheck = false;
      const live = () => controls.get(item.name)?.input === input && available(item.name);
      input.addEventListener('input', () => {
        const active = controls.get(item.name)?.item;
        if (!live() || isBusy || recovery.size || !editable(active)) return;
        const value = input.type === 'checkbox' ? input.checked : input.value;
        if (sameValue(active, value)) drafts.delete(item.name);
        else drafts.set(item.name, draftFor(active, value));
      });
      input.addEventListener('change', () => {
        if (live() && input.type === 'checkbox' && !isBusy && editable(controls.get(item.name)?.item)) handlers.action('toggle', item.name);
      });
      input.addEventListener('blur', event => {
        // Commands and checkbox activations own their serialized flush path.
        if (live() && input.type !== 'checkbox' && !isBusy && !actionPointer &&
            !event.relatedTarget?.closest('[data-form-action]')) handlers.change(item.name);
      });
      input.addEventListener('keydown', event => {
        if (live() && event.key === 'Enter' && !event.isComposing && input.type !== 'checkbox') {
          event.preventDefault(); handlers.change(item.name);
        }
      });
      row.append(caption, input, hint);
    }
    const reference = ['FormCatalogRef', 'FormEnumRef'].includes(item.value?.type) ? referenceActions(row, {control: item.name, row: null, column: null}) : null;
    return {row, caption, input, hint, item, reference};
  }
  const cellKey = (control, controlId, tableId, row, column) => JSON.stringify([control, controlId, tableId, row, column]);
  function discardTable(name) {
    for (const [key, draft] of cellDrafts) if (draft.control === name) { remember(key, name + ', row ' + draft.row + ', ' + draft.column, draft); cellDrafts.delete(key); }
  }
  function makeTable(item) {
    const row = element('section', 'form-table');
    const toolbar = element('div', 'table-toolbar'), heading = element('h2', 'table-title');
    const summary = element('span', 'table-summary'); summary.setAttribute('role', 'status');
    const clear = element('button', 'quiet table-clear', 'Clear selection');
    clear.type = 'button'; clear.dataset.formAction = 'select';
    clear.addEventListener('click', () => handlers.select(item.name, null));
    toolbar.append(heading, summary, clear);
    const help = element('p', 'table-help', 'Edit cells, then use a form command. Selecting a row first applies all pending edits.');
    help.id = idPrefix + 'table-help-' + ++serial;
    const scroll = element('div', 'table-scroll'); scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region'); scroll.setAttribute('aria-label', item.title || item.name);
    const table = element('table', 'data-table'), caption = element('caption', 'sr-only');
    const head = element('thead'), headerRow = element('tr');
    const selected = element('th', 'selection-heading', 'Current row'); selected.setAttribute('scope', 'col');
    headerRow.append(selected); head.append(headerRow);
    const body = element('tbody'); table.append(caption, head, body); scroll.append(table);
    const empty = element('p', 'table-empty', 'No rows.');
    row.append(toolbar, help, scroll, empty);
    return {row, heading, summary, clear, help, scroll, caption, headerRow, body, empty,
      headers: new Map(), rows: new Map(), item};
  }
  function makeCell(control, rowId, column) {
    const cell = element('td'), input = element('input', 'cell-input'); cell.append(input);
    input.id = idPrefix + 'cell-' + ++serial; input.autocomplete = 'off'; input.spellcheck = false;
    const name = control.item.name, controlId = control.item.controlId, tableId = control.item.tableId;
    const locator = {control: name, row: rowId, column: column.name};
    const key = cellKey(name, controlId, tableId, rowId, column.name);
    const currentCell = () => tableCell(controls.get(name)?.item, rowId, column.name);
    const live = () => available(name) && controls.get(name)?.item.tableId === tableId && controls.get(name)?.item.controlId === controlId &&
      controls.get(name)?.rows.get(rowId)?.cells.get(column.name)?.input === input;
    input.addEventListener('input', () => {
      const active = currentCell();
      if (!live() || isBusy || recovery.size || !editable(active)) return;
      const value = input.type === 'checkbox' ? input.checked : input.value;
      if (sameValue(active, value)) cellDrafts.delete(key);
      else cellDrafts.set(key, {...locator, controlId, tableId, ...draftFor(active, value)});
    });
    input.addEventListener('change', () => {
      if (live() && input.type === 'checkbox' && !isBusy && editable(currentCell())) handlers.action('toggle', locator);
    });
    input.addEventListener('blur', event => {
      if (live() && input.type !== 'checkbox' && !isBusy && !actionPointer &&
          !event.relatedTarget?.closest('[data-form-action]')) handlers.change(locator);
    });
    input.addEventListener('keydown', event => {
      if (live() && event.key === 'Enter' && !event.isComposing && input.type !== 'checkbox') {
        event.preventDefault(); handlers.change(locator);
      }
    });
    const reference = ['FormCatalogRef', 'FormEnumRef'].includes(column.type) ? referenceActions(cell, locator) : null;
    return {cell, input, type: column.type, key, reference};
  }
  function renderTable(control, model, active) {
    const item = control.item;
    const disabled = recovery.size > 0 || model.paused || model.busy || model.locked || !active || !item.enabled || !item.visible;
    control.heading.textContent = item.title || item.name;
    control.caption.textContent = (item.title || item.name) + '. ' + control.help.textContent;
    control.scroll.setAttribute('aria-label', item.title || item.name);
    control.summary.textContent = item.rows.length + (item.rows.length === 1 ? ' row' : ' rows') +
      (item.currentRow === null ? ' · No row selected' : ' · Selected row ' + item.currentRow);
    control.clear.disabled = disabled || item.currentRow === null;
    control.clear.setAttribute('aria-label', 'Clear selection in ' + (item.title || item.name));
    control.empty.hidden = item.rows.length > 0;
    const columns = new Set(item.columns.map(column => column.name));
    for (const [name, header] of control.headers) if (!columns.has(name)) { header.remove(); control.headers.delete(name); }
    item.columns.forEach((column, index) => {
      let header = control.headers.get(column.name);
      if (!header) { header = element('th'); header.setAttribute('scope', 'col'); control.headers.set(column.name, header); }
      header.textContent = column.title || column.name;
      header.title = column.type + (column.readOnly ? ' · Read-only' : '');
      if (control.headerRow.children[index + 1] !== header)
        control.headerRow.insertBefore(header, control.headerRow.children[index + 1] || null);
    });
    const rows = new Set(item.rows.map(row => row.id));
    for (const [id, row] of control.rows) if (!rows.has(id)) { row.node.remove(); control.rows.delete(id); }
    item.rows.forEach((data, position) => {
      let row = control.rows.get(data.id);
      if (!row) {
        const node = element('tr'), label = element('th', 'row-selector'); label.setAttribute('scope', 'row');
        const select = element('button', 'select-row'); select.type = 'button'; select.dataset.formAction = 'select';
        select.addEventListener('click', () => handlers.select(item.name, data.id));
        label.append(select); node.append(label); row = {node, select, cells: new Map()}; control.rows.set(data.id, row);
      }
      if (control.body.children[position] !== row.node) control.body.insertBefore(row.node, control.body.children[position] || null);
      const selected = item.currentRow === data.id;
      row.node.className = selected ? 'current-row' : '';
      row.select.textContent = (selected ? 'Selected ' : 'Select ') + data.id;
      row.select.setAttribute('aria-label', (selected ? 'Selected row ' : 'Select row ') + data.id + ' in ' + (item.title || item.name));
      row.select.setAttribute('aria-pressed', selected ? 'true' : 'false');
      row.select.disabled = disabled;
      for (const [name, cell] of row.cells) if (!columns.has(name)) { cell.cell.remove(); row.cells.delete(name); }
      item.columns.forEach((column, index) => {
        const value = data.values[index]; let cell = row.cells.get(column.name);
        if (cell && (cell.type !== column.type || cell.valueType !== value.type)) {
          cell.cell.remove(); cellDrafts.delete(cell.key); row.cells.delete(column.name); cell = null;
        }
        if (!cell) { cell = makeCell(control, data.id, column); cell.valueType = value.type; row.cells.set(column.name, cell); }
        if (row.node.children[index + 1] !== cell.cell) row.node.insertBefore(cell.cell, row.node.children[index + 1] || null);
        const field = tableCell(item, data.id, column.name), readOnly = !editable(field), input = cell.input;
        paintReference(cell.reference, field, (column.title || column.name) + ', row ' + data.id, disabled);
        input.type = value.type === 'Boolean' ? 'checkbox' : 'text';
        if (input.type === 'checkbox') input.dataset.formAction = 'toggle';
        else delete input.dataset.formAction;
        input.className = 'cell-input' + (value.type === 'Number' ? ' decimal-cell' : '');
        input.disabled = disabled || input.type === 'checkbox' && readOnly; input.readOnly = readOnly;
        input.setAttribute('aria-label', (column.title || column.name) + ', row ' + data.id);
        input.setAttribute('aria-describedby', control.help.id);
        input.setAttribute('aria-readonly', readOnly ? 'true' : 'false');
        input.title = inputHint(field);
        const draft = cellDrafts.get(cell.key), text = draft ? draft.value : value.type === 'Boolean' ? value.value : scalarText(value, field.editor);
        if (input.type === 'checkbox') input.checked = text === true;
        else if (input.value !== text) input.value = text;
        input.maxLength = value.type === 'Number' ? 144 : LIMITS.bytes;
        input.inputMode = value.type === 'Number' ? 'decimal' : 'text';
      });
    });
  }
  function reconcileDrafts() {
    for (const [name, draft] of drafts) {
      const item = current?.items.find(item => item.name === name);
      if (!matches(item, draft)) { remember('field:' + name, name, draft); drafts.delete(name); }
    }
    for (const [key, draft] of cellDrafts) {
      const item = current?.items.find(item => item.name === draft.control);
      const cell = tableCell(item, draft.row, draft.column);
      if (item?.tableId !== draft.tableId || item?.controlId !== draft.controlId || !matches(cell, draft)) {
        remember(key, draft.control + ', row ' + draft.row + ', ' + draft.column, draft); cellDrafts.delete(key);
      }
    }
  }
  function render(model) {
    lastModel = model;
    const savedFocus = captureFocus();
    if (model.busy && !isBusy) focusMemory = savedFocus;
    const wasBusy = isBusy; isBusy = model.busy; current = model.snapshot;
    reconcilePages(); reconcileDrafts();
    const active = current?.kind === 'form' && current.lifecycle === 'open';
    title.textContent = current?.title || 'Local form'; document.title = title.textContent + ' · Yadinassi';
    panel.setAttribute('aria-busy', model.busy ? 'true' : 'false');
    status.textContent = model.busy ? 'Working…' : !current ? 'Not connected' : current.uncertain || model.outcomeUnknown ? 'Outcome unknown'
      : model.transportFailed ? 'Connection lost' : model.paused ? 'Paused' : model.locked && current.lifecycle === 'open' ? 'Locked'
      : current.lifecycle === 'open' ? 'Connected' : current.lifecycle === 'cancelled' ? 'Cancelled'
      : current.lifecycle === 'failed' ? 'Failed' : 'Closed';
    status.className = 'badge ' + (current?.uncertain || model.outcomeUnknown ? 'unsafe' : active ? 'connected' : '');
    revision.textContent = current ? 'Revision ' + current.revision : 'Local session';
    refresh.disabled = model.paused || model.busy || !model.connected || model.exhausted || Boolean(model.refreshUnavailable);
    close.disabled = recovery.size > 0 || model.paused || model.busy || model.locked || !active;
    close.hidden = !current || current.kind === 'closed';
    error.textContent = model.error || ''; error.hidden = !model.error;
    lock.hidden = !(model.outcomeUnknown || current?.uncertain || model.transportFailed);
    lock.textContent = model.outcomeUnknown || current?.uncertain
      ? model.refreshUnavailable ? 'The outcome is unknown and this session is locked. Copy pending edits before leaving. Refresh and replay are unavailable.'
        : 'This session is locked because the host cannot determine the outcome. Refresh can inspect state but cannot unlock or repeat the action.'
      : model.refreshUnavailable ? 'Editing is locked and refresh is unavailable. Copy pending edits before leaving. No command will be retried.'
      : 'Editing is locked. Use Refresh state to read the host’s result before continuing. No command will be retried.';
    empty.hidden = Boolean(current && current.kind !== 'closed' && current.items.some(item => item.visible));
    empty.textContent = !current ? (model.busy ? 'Connecting to the local host…' : 'Open the complete launch URL to attach to a form.')
      : current.kind === 'closed' ? 'This form is ' + current.lifecycle + '. You can close this tab.' : 'No visible controls.';
    const names = new Set((current?.items || []).map(item => item.name));
    for (const [name, control] of controls) if (!names.has(name)) { remember('field:' + name, name, drafts.get(name)); control.row.remove(); control.tab?.remove(); controls.delete(name); drafts.delete(name); discardTable(name); }
    const nested = current?.items.some(item => item.kind === 'group');
    fields.className = 'fields' + (nested ? ' nested-layout' : '');
    const positions = new Map();
    for (const item of current?.items || []) {
      let control = controls.get(item.name);
      if (control && (control.item.kind !== item.kind || control.item.layoutKind !== item.layoutKind || control.item.value?.type !== item.value?.type || control.item.tableId !== item.tableId || control.item.controlId !== item.controlId)) {
        remember('field:' + item.name, item.name, drafts.get(item.name)); control.row.remove(); control.tab?.remove(); controls.delete(item.name); drafts.delete(item.name); discardTable(item.name); control = null;
      }
      if (!control) { control = item.kind === 'group' ? makeGroup(item) : item.kind === 'table' ? makeTable(item) : item.kind === 'decoration' ? {row: element('div', 'form-decoration'), item} : makeControl(item); controls.set(item.name, control); }
      control.item = item;
      const {row, caption, input, hint} = control;
      const parent = item.parent ? controls.get(item.parent).content : !nested && item.kind === 'button' ? actions : fields;
      const position = positions.get(parent) || 0; positions.set(parent, position + 1);
      if (parent.children[position] !== row) parent.insertBefore(row, parent.children[position] || null);
      row.hidden = !item.visible || current.kind === 'closed';
      if (item.kind === 'group') { renderGroup(control, model, active); continue; }
      if (item.kind === 'table') { renderTable(control, model, active); continue; }
      if (item.kind === 'decoration') { row.textContent = item.title; continue; }
      const readOnly = item.kind === 'field' && !editable(item);
      if (readOnly) { remember('field:' + item.name, item.name, drafts.get(item.name)); drafts.delete(item.name); }
      paintReference(control.reference, item, item.title || item.name, recovery.size > 0 || model.paused || model.busy || model.locked || !active);
      input.disabled = model.paused || (recovery.size > 0 && (item.kind !== 'button' || !current.discardCommands?.includes(item.name))) || model.busy || model.locked || !active || !item.enabled || !item.visible ||
        (item.kind === 'button' && item.readOnly) || (input.type === 'checkbox' && readOnly);
      input.readOnly = readOnly;
      if (item.kind === 'button') input.textContent = item.title || item.name;
      else {
        caption.textContent = item.title || item.name;
        input.setAttribute('aria-label', caption.textContent);
        row.className = 'field' + (item.value.type === 'Boolean' ? ' checkbox-field' : '') + (readOnly ? ' read-only' : '');
        const draft = drafts.get(item.name);
        const value = draft ? draft.value : item.value.type === 'Boolean' ? item.value.value : scalarText(item.value, item.editor);
        if (input.type === 'checkbox') input.checked = value === true;
        else if (input.value !== value) input.value = value;
        input.maxLength = item.value.type === 'Number' ? 144 : LIMITS.bytes;
        input.inputMode = item.value.type === 'Number' ? 'decimal' : 'text';
        hint.textContent = inputHint(item);
        hint.hidden = !hint.textContent;
      }
    }
    // A locked transport never authorizes a send. Local page inspection and
    // selectable raw-text recovery still work, without clearing any draft/lock.
    const lockedDrafts = model.locked && !model.busy ? [
      ...Array.from(drafts, ([name, draft]) => ({label: name, value: draft.value})),
      ...Array.from(cellDrafts.values(), draft => ({label: draft.control + ', row ' + draft.row + ', ' + draft.column, value: draft.value})),
    ] : [];
    recovered.hidden = recovery.size === 0 && lockedDrafts.length === 0;
    recovered.replaceChildren(element('p', '', recovery.size
      ? 'These inputs no longer match the host state and were not applied. Copy any text you need, then use Refresh state to discard them and continue.'
      : 'These unsubmitted inputs are retained while editing is locked. Copy any text you need before Refresh state discards them. Switching pages does not send or retry anything.'),
      ...[...recovery.values(), ...lockedDrafts].map(draft => element('p', 'draft-recovery-value', draft.label + ': ' + String(draft.value))));
    const nextMessages = current?.messages || [];
    // Rebuild only the bounded message list, never input nodes or host-supplied markup.
    messages.replaceChildren(...nextMessages.map(message => element('p', '', message)));
    messages.hidden = !nextMessages.length;
    actions.hidden = nested || !current || current.kind === 'closed' || !current.items.some(item => item.kind === 'button' && item.visible);
    if (!model.busy) { restoreFocus(wasBusy ? focusMemory : savedFocus); focusMemory = null; }
  }
  return {
    render,
    isAvailable: available,
    focusReference(locator) {
      const control = controls.get(locator.control);
      const target = locator.row === null ? control?.reference?.choose : control?.rows?.get(locator.row)?.cells.get(locator.column)?.reference?.choose;
      if (!target || target.disabled || target.closest('[hidden]')) return false;
      target.focus({preventScroll: true}); return true;
    },
    accept(change) {
      if (typeof change === 'string') drafts.delete(change);
      else if (!Object.hasOwn(change, 'row')) drafts.delete(change.control);
      else {
        const item = current?.items.find(item => item.name === change.control);
        cellDrafts.delete(cellKey(change.control, item?.controlId, item?.tableId, change.row, change.column));
      }
    },
    recover(change) {
      if (!Object.hasOwn(change, 'row')) {
        remember('field:' + change.control, change.control, drafts.get(change.control)); drafts.delete(change.control);
      } else {
        const item = current?.items.find(item => item.name === change.control);
        const key = cellKey(change.control, item?.controlId, item?.tableId, change.row, change.column);
        remember(key, change.control + ', row ' + change.row + ', ' + change.column, cellDrafts.get(key)); cellDrafts.delete(key);
      }
    },
    // Kept for the attachment host's existing lifecycle API. Reconciliation
    // protects raw inputs on every authoritative update, not only takeovers.
    beginOwnershipReconcile() {},
    endOwnershipReconcile() {},
    clearDrafts() { drafts.clear(); cellDrafts.clear(); recovery.clear(); },
    hasDrafts() { return drafts.size + cellDrafts.size + recovery.size > 0; },
    changes(only) {
      if (recovery.size) throw new FormError('draft_changed');
      const changes = [];
      if (only !== undefined && !available(only)) return changes;
      if (only === undefined && ([...drafts.keys()].some(name => !available(name)) ||
          [...cellDrafts.values()].some(draft => !available(draft.control)))) throw new FormError('draft_hidden');
      for (const item of current?.items || []) {
        if (item.kind === 'table') {
          for (const row of item.rows) for (const column of item.columns) {
            if (only !== undefined && (typeof only !== 'object' || only.control !== item.name || only.row !== row.id || only.column !== column.name)) continue;
            const key = cellKey(item.name, item.controlId, item.tableId, row.id, column.name), draft = cellDrafts.get(key);
            if (!draft) continue;
            const field = tableCell(item, row.id, column.name), value = typedInput(field, draft.value);
            if (!scalarEqual(value, field.value)) changes.push({control: item.name, row: row.id, column: column.name, value});
            else cellDrafts.delete(key);
          }
        } else {
          const draft = drafts.get(item.name);
          if (!draft || only !== undefined && item.name !== only) continue;
          const value = typedInput(item, draft.value);
          if (!scalarEqual(value, item.value)) changes.push({control: item.name, value});
          else drafts.delete(item.name);
        }
      }
      return changes;
    },
  };
}

return {createFormView};
})();
const __formApp = (() => {
const {FormClient, FormError, tableCell, scalarEqual, createTransport, takeSessionCapability} = __formClient;
const {createFormView} = __formView;
const {createBrowserHost, AttachmentRefusal} = __browserAttachment;

/** Serialize UI intents before the first await, including blur followed by a command. */
function mountForm(environment, root, options = {}) {
  const browserHost = options.transport ? null : createBrowserHost(environment, root);
  root = browserHost?.content || root;
  let client = null, token = browserHost?.launcher || null, queuedToken = null, busy = false, error = '';
  const view = createFormView(environment.document, root, {
    reference: options.onReference ? action => run('reference', action) : null,
    change: name => run('change', name), select: (name, row) => run('select', name, row), action: (event, name) => run(event, name), refresh: () => refresh(),
  });
  const paint = () => view.render({paused: Boolean(options.referenceActive?.() || options.businessBlocked?.()), snapshot: client?.snapshot || null, busy, error, connected: Boolean(token),
    locked: client?.locked ?? true, outcomeUnknown: client?.outcomeUnknown || false,
    transportFailed: client?.transportFailed || false, exhausted: client?.exhausted || false,
    refreshUnavailable: Boolean(options.transport && client?.transportFailed)});
  const showError = caught => { error = caught instanceof FormError || caught?.preDispatch === true ? caught.message : new FormError('transport').message; };
  const finish = () => {
    busy = false; paint(); options.onChange?.(); browserHost?.notify();
    if (queuedToken) { const next = queuedToken; queuedToken = null; connect(next); }
  };
  async function connect(incoming) {
    if (busy) { queuedToken = incoming; return; }
    busy = true; error = '';
    if (incoming !== token || !client) {
      token = incoming; view.clearDrafts();
      client = new FormClient(options.transport || createTransport(environment.fetch.bind(environment), token));
    }
    paint();
    try { await client.hello(); view.clearDrafts(); }
    catch (caught) { showError(caught); }
    finally { finish(); }
  }
  async function sendChange(change) {
    const before = client.snapshot;
    let accepted = false;
    try { await client.event(Object.hasOwn(change, 'row') ? 'cell' : 'change', change); accepted = true; }
    catch (caught) {
      // event_failed can mean assignment failed before OnChange (e.g. an
      // aggregate budget). Only consume a visibly completed target change.
      if (caught?.code === 'event_failed' && client.snapshot !== before && !client.transportFailed) {
        const oldItem = before.items.find(item => item.name === change.control);
        const newItem = client.snapshot.items.find(item => item.name === change.control);
        const oldField = Object.hasOwn(change, 'row') ? tableCell(oldItem, change.row, change.column) : oldItem;
        const newField = Object.hasOwn(change, 'row') ? tableCell(newItem, change.row, change.column) : newItem;
        accepted = Boolean(newField && oldItem.controlId === newItem.controlId && oldItem.tableId === newItem.tableId &&
          !scalarEqual(newField.value, oldField.value));
        if (!accepted) view.recover(change);
      }
      throw caught;
    }
    finally {
      if (accepted && client.snapshot !== before && !client.transportFailed) view.accept(change);
      paint();
    }
  }
  function referenceTarget(action) {
    const item = client.snapshot.items.find(item => item.name === action.control);
    const field = action.row === null && action.column === null ? item : tableCell(item, action.row, action.column);
    if (!field || field.kind !== 'field' || !field.visible || !field.enabled || field.readOnly || field.view === 'label' ||
        !['FormCatalogRef', 'FormEnumRef'].includes(field.value.type)) throw new FormError('unavailable');
    return {value: field.value, controlId: item.controlId, tableId: item.tableId};
  }
  async function run(event, name, row) {
    if (['change', 'toggle'].includes(event) && options.isActive && !options.isActive()) return;
    if (busy || !client || client.locked || options.businessBlocked?.() || options.referenceActive?.() && event !== 'reference') return;
    const reference = event === 'reference';
    if (reference && !options.onReference) return;
    const referenceStart = reference && ['begin', 'clear'].includes(name?.action);
    if ((['change', 'toggle', 'command', 'select'].includes(event) || referenceStart) && !view.isAvailable(name)) return;
    let target;
    if (referenceStart) {
      try { target = referenceTarget(name); } catch (caught) { showError(caught); paint(); return; }
    }
    // Only an explicit host policy may discard unvalidated local drafts. Keep
    // them until an authoritative response, including a recoverable handler error.
    if (event === 'command' && client.snapshot.discardCommands?.includes(name)) {
      busy = true; error = ''; paint();
      const before = client.snapshot;
      try { await client.event('command', {control: name}); }
      catch (caught) { showError(caught); }
      finally {
        if (client.snapshot !== before && !client.transportFailed && !client.outcomeUnknown && !client.snapshot.uncertain) view.clearDrafts();
        finish();
      }
      return;
    }
    // Validate the whole local draft before applying the first field, then serialize.
    let changes;
    try {
      // A picker cancellation must not validate unrelated raw filter text or drafts.
      changes = reference && !referenceStart ? [] : view.changes(event === 'change' ? name : undefined);
      if (event === 'toggle') {
        // Validate every draft first, then apply the newly activated checkbox
        // last, even when declaration order puts it before the field just left.
        const target = change => typeof name === 'string'
          ? !Object.hasOwn(change, 'row') && change.control === name
          : change.control === name.control && change.row === name.row && change.column === name.column;
        changes = [...changes.filter(change => !target(change)), ...changes.filter(target)];
      }
    }
    catch (caught) { showError(caught); paint(); return; }
    if (['change', 'toggle'].includes(event) && !changes.length) { paint(); return; }
    busy = true; error = ''; paint();
    try {
      for (const change of changes) {
        if (options.businessBlocked?.()) throw new FormError('owned_child_open');
        // An earlier handler may delete, retype or supersede a later draft. Do not
        // retarget it or run a command that silently lost part of the user's edit.
        const locator = Object.hasOwn(change, 'row') ? change : change.control;
        const pending = view.changes(locator);
        if (!pending.some(value => JSON.stringify(value) === JSON.stringify(change))) throw new FormError('draft_changed');
        await sendChange(change);
      }
      if (options.businessBlocked?.()) throw new FormError('owned_child_open');
      if ((['command', 'select'].includes(event) || referenceStart) && !view.isAvailable(name)) throw new FormError('draft_changed');
      if (reference) {
        if (referenceStart) {
          const latest = referenceTarget(name);
          if (latest.controlId !== target.controlId || latest.tableId !== target.tableId || !scalarEqual(latest.value, target.value))
            throw new FormError('draft_changed');
        }
        let nested;
        try { nested = await options.onReference({revision: client.snapshot.revision, action: name}); }
        catch (caught) { if (caught?.preDispatch !== true) client.transportFailed = true; throw caught; }
        client.adopt(nested);
      } else if (event === 'command') await client.event('command', {control: name});
      else if (event === 'select') await client.event('select', {control: name, row});
      else if (event === 'close') await client.event('close');
    } catch (caught) { showError(caught); }
    finally { finish(); }
  }
  async function reconcileOwnership() {
    if (busy) throw new AttachmentRefusal('busy');
    if (!client || client.transportFailed || client.outcomeUnknown) throw new FormError('transport');
    busy = true; view.beginOwnershipReconcile(); paint();
    try { return await (client.snapshot ? client.resync() : client.hello()); }
    finally { finish(); view.endOwnershipReconcile(); }
  }
  async function recoverReadOnly() {
    if(busy||!client||client.outcomeUnknown||client.snapshot?.uncertain)throw new FormError('transport');
    busy=true;view.beginOwnershipReconcile();paint();
    try { return await (client.snapshot?client.resync():client.hello()); }
    finally { finish();view.endOwnershipReconcile(); }
  }
  async function refresh() {
    if (busy || !client || options.businessBlocked?.() || options.referenceActive?.() || options.transport && client.transportFailed) return;
    busy = true; error = ''; paint();
    try { await client.resync(); view.clearDrafts(); }
    catch (caught) { showError(caught); }
    finally { finish(); }
  }
  const reattach = () => {
    try {
      const incoming = takeSessionCapability(environment.location, environment.history);
      if (incoming) return connect(incoming);
      if (!token) { error = new FormError('session_missing').message; paint(); }
    } catch { error = new FormError('session_missing').message; paint(); }
  };
  if (!options.transport && !browserHost?.enabled) environment.addEventListener('hashchange', reattach);
  if (!options.transport) environment.addEventListener('beforeunload', event => {
    if (hasPending()) { event.preventDefault(); event.returnValue = ''; }
  });
  const hasPending = () => busy || Boolean(client?.snapshot?.dirty || client?.snapshot?.uncertain || client?.outcomeUnknown || client?.transportFailed || view.hasDrafts());
  const lock = () => { if (client) client.transportFailed = true; error = new FormError('transport').message; paint(); };
  // A completion is an already executed trusted host event, not a second browser
  // request. Preserve raw drafts/recovery and consume only its exact snapshot.
  const adoptExternal = reply => {
    if (!client || busy || client.busy || client.locked) throw new FormError('transport');
    error = '';
    try { client.adopt(reply,1); }
    catch (caught) {
      showError(caught);
      if (client.transportFailed || client.outcomeUnknown) throw caught;
    }
    paint();
  };
  paint();
  if (browserHost?.enabled) {
    client = new FormClient(browserHost.transport); token = 'attached';
    browserHost.setPending(hasPending, () => Boolean(client.transportFailed || client.outcomeUnknown || client.snapshot?.uncertain));
    browserHost.setInspectionAllowed(() => Boolean(client.locked && !busy && !client.busy && !options.referenceActive?.() &&
      client.snapshot?.items.some(item => item.kind === 'group')));
  }
  const ready = options.transport ? connect('embedded') : browserHost.enabled ? browserHost.start(reconcileOwnership) : token ? connect(token) : reattach();
  return {ready, refresh, reconcileOwnership, recoverReadOnly, adoptExternal, run, repaint: paint, reference: action => run('reference', action), reattach, hasPending, lock, browserHost, get client() { return client; }, view};
}

if (typeof window !== 'undefined' && window.document?.getElementById('app')) {
  mountForm(window, window.document.getElementById('app'));
}

return {mountForm};
})();
const __configurationReports = (() => {
/** Read-only stock projections. A label is never a reference or write capability. */
const {FormError, validateScalar, scalarText} = __formClient;
const keys = (v,names) => v !== null && typeof v === 'object' && !Array.isArray(v) &&
  Object.keys(v).length === names.length && names.every(n => Object.hasOwn(v,n));
const text = (v,n) => typeof v === 'string' && (n === undefined || v.length <= n*2 && [...v].length <= n) &&
  !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(v);
const views = ['Movements','Balance','Turnovers','BalanceAndTurnovers'];
const statement = value => value?.view==='BalanceAndTurnovers';
const ticket = (v,prefix) => typeof v==='string' && new RegExp('^'+prefix+'-[0-9a-f]{32}-[1-9][0-9]{0,15}$').test(v);
const rowToken = value => typeof value==='string' && /^[0-9a-f]{32}$/.test(value);
const safe = state => state?.kind!=='closed' && !state?.choice && !state?.uncertain && !state?.posting?.some(p=>['uncertain','committed'].includes(p.state));
const date = value => {
  if (!text(value,19) || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(value)) return false;
  const [year,month,day,hour,minute,second]=value.match(/\d+/g).map(Number);
  const leap=year%4===0 && (year%100!==0 || year%400===0);
  return year>=1 && month>=1 && month<=12 && day>=1 && day<=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][month-1] && hour<24 && minute<60 && second<60;
};
function filterValues(values,declared) {
  return Array.isArray(values) && values.length===declared.filters.length && values.every((v,i)=>
    keys(v,['id','mode','text']) && v.id===declared.filters[i].id && ['all','empty','selected'].includes(v.mode) && text(v.text) &&
    (v.mode!=='all' || v.text==='') && (v.mode!=='empty' || v.text==='(empty reference)'));
}
function choiceNavigation(choice) {
  if(!Object.hasOwn(choice,'navigation'))return true;
  const nav=choice.navigation;
  if(choice.error!==null)return choice.error==='snapshot_limit'&&nav===null&&choice.rows.length===0;
  if(!keys(nav,['page','pages','total','query','previous','next']) ||
      !['page','pages','total'].every(k=>Number.isSafeInteger(nav[k])) || nav.total<0 ||
      nav.pages!==Math.max(1,Math.ceil(nav.total/32)) || nav.page<1 || nav.page>nav.pages || !text(nav.query,128) ||
      choice.rows.length!==Math.min(32,Math.max(0,nav.total-(nav.page-1)*32)) ||
      (nav.previous===null)!==(nav.page===1) || (nav.next===null)!==(nav.page===nav.pages))return false;
  const cursors=[nav.previous,nav.next].filter(v=>v!==null);
  return new Set(cursors).size===cursors.length&&cursors.every(v=>typeof v==='string'&&/^report-choice-page-[0-9a-f]{32}$/.test(v));
}
function setupValid(setup,reports) {
  const declared=reports.find(r=>r.id===setup?.report);
  if(!keys(setup,['report','ticket','filters','choice']) || !statement(declared) || !ticket(setup.ticket,'setup') || !filterValues(setup.filters,declared))return false;
  const choice=setup.choice;if(choice===null)return true;
  const paged=Object.hasOwn(choice,'navigation');
  if(!keys(choice,['filter','ticket','code','rows','error',...(paged?['navigation']:[])]) || !declared.filters.some(f=>f.id===choice.filter) || !ticket(choice.ticket,'choice') || !text(choice.code,64) ||
     !(paged?[null,'snapshot_limit']:[null,'too_many_matches']).includes(choice.error) || !Array.isArray(choice.rows) || choice.rows.length>32 || choice.error!==null && choice.rows.length || !choiceNavigation(choice))return false;
  const seen=new Set();return choice.rows.every(row=>{
    if(!keys(row,['choice','code','description']) || !rowToken(row.choice) || seen.has(row.choice) || !text(row.code,64) || !text(row.description,1024))return false;
    seen.add(row.choice);return true;
  });
}
function validReportRequest(params,state) {
  const declared=state?.reports?.find(r=>r.id===params?.report), extra=statement(declared)?['periodicity','setup']:[];
  if (!keys(params,['report','at','start','end',...extra]) || !declared || !safe(state)) return false;
  const bounds=declared.view==='Movements' ? params.at===null && params.start===null && params.end===null
    : declared.view==='Balance' ? date(params.at) && params.start===null && params.end===null
    : params.at===null && date(params.start) && date(params.end) && params.start<=params.end;
  return bounds && (!statement(declared) || declared.periodicities.includes(params.periodicity) &&
    params.start>='1900-01-01T00:00:00' && params.end<='2099-12-31T23:59:59' &&
    state.reportSetup?.report===params.report && state.reportSetup.ticket===params.setup && !state.reportSetup.choice);
}
function validRecorderRequest(params,state) {
  return keys(params,['recorder','request']) && typeof params.recorder==='string' && /^recorder-[0-9a-f]{32}$/.test(params.recorder)
    && text(params.request,64) && /^[\x20-\x7e]{1,64}$/.test(params.request) && safe(state)
    && state.report?.view==='Movements' && state.report.rows.some(row=>row.some(cell=>cell.type==='Document' && cell.recorder===params.recorder));
}
function validReportAction(method,params,state) {
  if(!safe(state))return false;
  if(method==='application.reportPage'){
    const page=state?.report?.page;
    return keys(params,['snapshot','cursor']) && !!page && page.snapshot===params.snapshot && [page.cursor,page.previous,page.next].includes(params.cursor) && params.cursor!==null;
  }
  if(method!=='application.reportSetup')return false;
  const declared=state?.reports?.find(r=>r.id===params?.report);if(!statement(declared))return false;
  if(params.action==='open')return keys(params,['report','action']);
  const setup=state.reportSetup;
  if(!setup || setup.report!==params.report || setup.ticket!==params.ticket)return false;
  const base=['report','ticket','action'];
  if(['begin','clear','empty'].includes(params.action))return keys(params,[...base,'filter']) && setup.choice===null && declared.filters.some(f=>f.id===params.filter);
  if(!setup.choice || setup.choice.ticket!==params.choice)return false;
  if(params.action==='filter')return keys(params,[...base,'choice','code']) && text(params.code,64);
  if(params.action==='search')return Object.hasOwn(setup.choice,'navigation')&&keys(params,[...base,'choice','query'])&&text(params.query,128);
  if(params.action==='page')return keys(params,[...base,'choice','cursor'])&&[setup.choice.navigation?.previous,setup.choice.navigation?.next].filter(Boolean).includes(params.cursor);
  if(params.action==='refresh')return Object.hasOwn(setup.choice,'navigation')&&keys(params,[...base,'choice']);
  if(params.action==='cancel')return keys(params,[...base,'choice']);
  return params.action==='apply' && keys(params,[...base,'choice','value']) && setup.choice.error===null && setup.choice.rows.some(r=>r.choice===params.value);
}
function pageValid(page,rows) {
  if(!keys(page,['snapshot','cursor','previous','next','offset','total']) || !/^report-[A-Za-z0-9_-]{32}-[1-9][0-9]{0,15}$/.test(page.snapshot) ||
     !Number.isSafeInteger(page.offset) || !Number.isSafeInteger(page.total) || page.offset<0 || page.offset>page.total || rows.length>50 ||
     page.offset+rows.length>page.total || page.total>0 && !rows.length || (page.previous===null)!==(page.offset===0) || (page.next===null)!==(page.offset+rows.length===page.total))return false;
  const cursors=[page.cursor,...[page.previous,page.next].filter(v=>v!==null)];
  return cursors.every(v=>typeof v==='string' && /^page-[A-Za-z0-9_-]{32}$/.test(v)) && new Set(cursors).size===cursors.length;
}
function validateReports(state,previous) {
  const enabled=Object.hasOwn(state,'reports');
  if (enabled !== Object.hasOwn(state,'report') || previous && enabled!==Object.hasOwn(previous,'reports')) throw new FormError('transport');
  if (!enabled) { if(Object.hasOwn(state,'reportSetup'))throw new FormError('transport'); return; }
  if (!Array.isArray(state.reports) || state.reports.length>96 || previous && JSON.stringify(state.reports)!==JSON.stringify(previous.reports)) throw new FormError('transport');
  const seen=new Set();
  for (const report of state.reports) {
    if (!keys(report,['id','title','view',...(statement(report)?['periodicities','filters']:[])]) || !text(report.id,128) || !/^[\p{ID_Start}_][\p{ID_Continue}]*$/u.test(report.id) ||
        seen.has(report.id) || !text(report.title,256) || !views.includes(report.view)) throw new FormError('transport');
    if(statement(report)){
      if(!Array.isArray(report.periodicities) || !report.periodicities.length || report.periodicities.length>3 || new Set(report.periodicities).size!==report.periodicities.length ||
         report.periodicities.some(p=>!['None','Day','Month'].includes(p)) || !Array.isArray(report.filters) || report.filters.length>16 || new Set(report.filters.map(f=>f?.id)).size!==report.filters.length ||
         report.filters.some(f=>!keys(f,['id','title']) || !text(f.id,128) || !/^[\p{ID_Start}_][\p{ID_Continue}]*$/u.test(f.id) || !text(f.title,128)))throw new FormError('transport');
    }
    seen.add(report.id);
  }
  if(Object.hasOwn(state,'reportSetup')!==state.reports.some(statement) || state.reportSetup!==undefined && state.reportSetup!==null && !setupValid(state.reportSetup,state.reports))throw new FormError('transport');
  if (state.report===null) return;
  const result=state.report, declared=state.reports.find(r=>r.id===result?.report), extra=statement(declared)?['periodicity','setup','filters','page']:[];
  const request={report:result.report,at:result.at,start:result.start,end:result.end,...(statement(declared)?{periodicity:result.periodicity,setup:result.setup}:{})};
  if (!keys(result,['report','view','at','start','end','columns','rows',...extra]) || !declared || declared.view!==result.view ||
      !validReportRequest(request,{...state,choice:null,posting:[],uncertain:false}) ||
      !Array.isArray(result.columns) || !result.columns.length || result.columns.length>32 ||
      !Array.isArray(result.rows) ||
      statement(declared) && (!filterValues(result.filters,declared) || !pageValid(result.page,result.rows) ||
        result.filters.some((f,i)=>f.id!==state.reportSetup.filters[i].id || f.mode!==state.reportSetup.filters[i].mode))) throw new FormError('transport');
  for (const column of result.columns) {
    if (!keys(column,['name','type']) || !text(column.name,128) ||
        !['String','Number','Boolean','Date','Catalog','Document'].includes(column.type)) throw new FormError('transport');
  }
  for (const row of result.rows) {
    if (!Array.isArray(row) || row.length!==result.columns.length) throw new FormError('transport');
    row.forEach((cell,index)=>{
      if (cell?.type!==result.columns[index].type) throw new FormError('transport');
      if (['Catalog','Document'].includes(cell.type)) {
        if (!keys(cell,['type','text',...(Object.hasOwn(cell,'recorder')?['recorder']:[])]) || !text(cell.text) || Object.hasOwn(cell,'recorder') && (cell.type!=='Document' || result.view!=='Movements' || result.columns[index].name!=='Recorder' || typeof cell.recorder!=='string' || !/^recorder-[0-9a-f]{32}$/.test(cell.recorder))) throw new FormError('transport');
      } else validateScalar(cell);
    });
  }
}
function validateReportReply(result,request,previous) {
  if(result.error!==null)return;
  const state=result.state;
  if(request.method==='application.report'){
    if(!state.report || Object.keys(request.params).some(k=>state.report[k]!==request.params[k]))throw new FormError('transport');
    if(statement(state.report) && state.report.page.offset!==0)throw new FormError('transport');
  }
  if(request.method==='application.reportPage'){
    const prior=previous?.report,next=state.report;
    const header=value=>Object.fromEntries(Object.entries(value).filter(([k])=>!['page','rows'].includes(k)));
    if(!prior?.page || !next?.page || next.page.snapshot!==request.params.snapshot || next.page.cursor!==request.params.cursor ||
       next.page.total!==prior.page.total || JSON.stringify(header(prior))!==JSON.stringify(header(next)))throw new FormError('transport');
  }
  if(request.method==='application.reportSetup'){
    const next=state.reportSetup,old=previous?.reportSetup,action=request.params.action;
    if(!next || next.report!==request.params.report || state.report!==null)throw new FormError('transport');
    if(action!=='open'){
      if(!old || old.ticket!==request.params.ticket)throw new FormError('transport');
      const changed=['apply','empty','clear'].includes(action);
      if(changed===(next.ticket===old.ticket) || !changed && JSON.stringify(next.filters)!==JSON.stringify(old.filters))throw new FormError('transport');
      if(['begin','filter','search','page','refresh'].includes(action)){
        if(!next.choice || next.choice.filter!==(action==='begin'?request.params.filter:old.choice?.filter) || next.choice.ticket===old.choice?.ticket)throw new FormError('transport');
        if(action==='page' && (next.choice.code!==old.choice.code || next.choice.navigation?.total!==old.choice.navigation?.total || next.choice.navigation?.query!==old.choice.navigation?.query ||
          next.choice.navigation?.page!==old.choice.navigation.page+(request.params.cursor===old.choice.navigation.next?1:-1)))throw new FormError('transport');
        if(action==='search' && next.choice.navigation && (next.choice.code!=='' || next.choice.navigation.query!==request.params.query || next.choice.navigation.page!==1))throw new FormError('transport');

      }else if(next.choice!==null)throw new FormError('transport');
    }
  }
}
function reportCellText(cell) {
  return ['Catalog','Document'].includes(cell.type) ? cell.text : scalarText(cell);
}
function createReportPanel(document, host, request, blocked, command=null, options={}) {
  const el=(tag,content='')=>{const n=document.createElement(tag);n.textContent=options.localize?options.localize(content):content;return n;};
  const title=el('h2','Stock reports'), navigation=el('nav'), controls=el('div'), filters=el('section'), output=el('div'), notice=el('p');
  host.className='configuration-reports';host.dataset.formAction='application-navigation';host.setAttribute('aria-label','Saved stock reports');host.hidden=true;
  navigation.setAttribute('aria-label','Declared stock reports');notice.setAttribute('role','status');filters.setAttribute('aria-label','Statement catalog filters');
  const input=(labelText)=>{const label=el('label',labelText),field=el('input');field.type='datetime-local';field.step='1';field.setAttribute('aria-label',labelText);label.append(field);controls.append(label);return {label,field};};
  const at=input('Balance before moment (exclusive)'), start=input('From moment (inclusive)'), end=input('Through moment (inclusive)');
  const now=new Date(),pad=v=>String(v).padStart(2,'0');
  const today=`${String(now.getFullYear()).padStart(4,'0')}-${pad(now.getMonth()+1)}-${pad(now.getDate())}`;
  at.field.value=today+'T23:59:59';start.field.value=today+'T00:00:00';end.field.value=today+'T23:59:59';
  const periodLabel=el('label','Statement periodicity'),period=el('select');period.setAttribute('aria-label','Statement periodicity');periodLabel.append(period);controls.append(periodLabel);
  const show=el('button','Show saved stock');show.type='button';show.addEventListener('pointerdown',event=>event.preventDefault());controls.append(show);
  const download=el('button','Download displayed report (JSON)');download.type='button';download.hidden=true;
  download.addEventListener('pointerdown',event=>event.preventDefault());
  host.append(title,el('p','Read-only saved database state. Unsaved form edits are not included. No movement or total can be edited here.'),navigation,controls,filters,notice,download,output);
  let state=null, selected=null, busy=false, localError='', lastResult=undefined, periodOwner=null, navigationGeneration=0;
  const invoke=(method,params)=>method==='application.report'?request(params):command ? command(method,params):Promise.reject(new FormError('unavailable'));
  const button=(parent,label,disabled,action)=>{const b=el('button',label);b.type='button';b.disabled=disabled;b.addEventListener('pointerdown',event=>event.preventDefault());b.addEventListener('click',()=>{if(!b.disabled)action();});parent.append(b);return b;};
  async function run(method,params) {
    if(busy || blocked() || !state)return;
    if(method==='application.report' ? !validReportRequest(params,state):!validReportAction(method,params,state))return;
    const generation=navigationGeneration;
    busy=true;localError='';paint();
    try{const result=await invoke(method,params);if(generation===navigationGeneration && result?.error)localError=result.error==='report_busy'?'Resolve the pending saved operation first.':'This report is unavailable or exceeds the bounded result limit.';}
    catch{if(generation===navigationGeneration)localError='Report request did not finish. It will not be repeated automatically.';}
    finally{busy=false;paint();}
  }
  function drawFilters(report,disabled) {
    filters.replaceChildren();filters.hidden=!statement(report);if(filters.hidden)return;
    const setup=state.reportSetup?.report===selected?state.reportSetup:null;
    if(!setup){
      filters.append(el('p','Prepare the statement filters before reading. All dimensions start unfiltered.'));
      button(filters,'Prepare statement',disabled,()=>run('application.reportSetup',{report:selected,action:'open'}));return;
    }
    const base={report:selected,ticket:setup.ticket};
    for(const filter of setup.filters){
      const line=el('div'),declared=report.filters.find(f=>f.id===filter.id);
      line.append(el('span',declared.title+': '+(filter.mode==='all'?'All saved values':filter.text)));
      button(line,'Choose '+declared.title,disabled || setup.choice!==null,()=>run('application.reportSetup',{...base,action:'begin',filter:filter.id}));
      button(line,'All '+declared.title,disabled || setup.choice!==null,()=>run('application.reportSetup',{...base,action:'clear',filter:filter.id}));
      button(line,'Empty '+declared.title,disabled || setup.choice!==null,()=>run('application.reportSetup',{...base,action:'empty',filter:filter.id}));
      filters.append(line);
    }
    const choice=setup.choice;if(!choice)return;
    const picker=el('section'),label=el('label','Exact code'),code=el('input');
    picker.setAttribute('aria-label','Statement filter choice');picker.append(el('h3','Choose '+choice.filter));
    code.type='text';code.maxLength=64;code.value=choice.code;code.setAttribute('aria-label','Statement exact code');code.disabled=disabled;label.append(code);picker.append(label);
    const captured={...base,choice:choice.ticket};
    const search=()=>{if(!text(code.value,64)){localError='Enter an exact code of at most 64 characters.';paint();return;}run('application.reportSetup',{...captured,action:'filter',code:code.value});};
    button(picker,'Find statement code',disabled,search);
    if(Object.hasOwn(choice,'navigation')){
      const queryLabel=el('label','Search saved references'),query=el('input');query.type='search';query.maxLength=128;
      query.value=choice.navigation?.query||'';query.setAttribute('aria-label','Statement reference search');query.disabled=disabled;queryLabel.append(query);picker.append(queryLabel);
      const searchReferences=()=>{if(!text(query.value,128)){localError='Search is limited to 128 characters.';paint();return;}run('application.reportSetup',{...captured,action:'search',query:query.value});};
      button(picker,'Search statement references',disabled,searchReferences);
      query.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.isComposing){event.preventDefault();searchReferences();}});
      button(picker,'Refresh statement choices',disabled,()=>run('application.reportSetup',{...captured,action:'refresh'}));
      const nav=choice.navigation;
      if(nav){
        picker.append(el('p',`Page ${nav.page} of ${nav.pages}; ${nav.total} matching references`));
        button(picker,'Previous statement choices',disabled||!nav.previous,()=>run('application.reportSetup',{...captured,action:'page',cursor:nav.previous}));
        button(picker,'Next statement choices',disabled||!nav.next,()=>run('application.reportSetup',{...captured,action:'page',cursor:nav.next}));
      }
    }
    button(picker,'Cancel statement choice',disabled,()=>run('application.reportSetup',{...captured,action:'cancel'}));
    code.addEventListener('keydown',event=>{if(event.key==='Enter' && !event.isComposing){event.preventDefault();search();}});
    picker.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();run('application.reportSetup',{...captured,action:'cancel'});}});
    if(choice.error)picker.append(el('p',choice.error==='snapshot_limit'?'Reference snapshot limit exceeded. Enter an exact code; no partial choices are shown.':'Too many matches. Enter an exact code; no partial choices are shown.'));
    for(const row of choice.rows)button(picker,row.description || row.code,disabled,()=>run('application.reportSetup',{...captured,action:'apply',value:row.choice}));
    if(!choice.error && !choice.rows.length)picker.append(el('p','No matching saved record.'));
    filters.append(picker);
  }
  function paint() {
    host.hidden=!state?.reports?.length || options.visible?.()===false;if(host.hidden)return;
    if(!state.reports.some(r=>r.id===selected))selected=state.reports[0].id;
    const disabled=busy || blocked(), report=state.reports.find(r=>r.id===selected);
    navigation.replaceChildren();
    for(const item of state.reports){const b=button(navigation,item.title,disabled,()=>{if(busy || blocked())return;selected=item.id;navigationGeneration++;localError='';paint();});b.setAttribute('aria-pressed',String(item.id===selected));}
    at.label.hidden=report.view!=='Balance';start.label.hidden=end.label.hidden=!['Turnovers','BalanceAndTurnovers'].includes(report.view);
    periodLabel.hidden=!statement(report);
    if(periodOwner!==report.id){period.replaceChildren();for(const name of report.periodicities || []){const option=el('option',name);option.value=name;period.append(option);}period.value=report.periodicities?.[0] || '';periodOwner=report.id;}
    for(const field of [at.field,start.field,end.field,period])field.disabled=disabled;
    const setup=state.reportSetup?.report===selected?state.reportSetup:null;
    show.disabled=disabled || statement(report) && (!setup || setup.choice!==null);
    notice.textContent=localError || (disabled?'Finish the current selection or uncertain operation before reading stock.':'');
    drawFilters(report,disabled);
    const result=state.report?.report===selected?state.report:null;
    download.hidden=!options.download || !result;
    download.disabled=disabled;
    const downloadLabel=result?.page ? 'Download displayed page (JSON)' : 'Download displayed report (JSON)';
    download.textContent=options.localize?.(downloadLabel) ?? downloadLabel;
    // Button state changes with the queue even when the immutable page does not.
    if(result!==lastResult || result?.page || result?.rows.some(row=>row.some(cell=>cell.recorder))){output.replaceChildren();lastResult=result;
      if(result){const table=el('table'),header=el('tr'),head=el('thead'),body=el('tbody');
        table.setAttribute('aria-label',report.title+' results');
        for(const column of result.columns)header.append(el('th',column.name));head.append(header);table.append(head,body);
        for(const values of result.rows){const row=el('tr');for(const cell of values){const td=el('td');
          if(cell.recorder && options.openRecorder){const open=button(td,cell.text,disabled,()=>{if(!busy&&!blocked())options.openRecorder(cell.recorder);});open.setAttribute('aria-label','Открыть регистратор: '+cell.text);}
          else td.textContent=reportCellText(cell);row.append(td);}body.append(row);}
        const bounds=result.view==='Balance'?`Displayed balance before ${result.at} (exclusive).`:['Turnovers','BalanceAndTurnovers'].includes(result.view)?`Displayed saved period from ${result.start} through ${result.end} (inclusive).`:'Displayed saved movements, without a period filter.';
        output.append(el('p',bounds+' Editing the controls does not change this result until Show saved stock.'));
        if(statement(result)){
          output.append(el('p',`Statement periodicity: ${result.periodicity}. Opening is strictly before the start; sparse boundary rows do not fill every empty day or month.`));
          for(const filter of result.filters)output.append(el('p',filter.id+': '+(filter.mode==='all'?'All saved values':filter.text)));
        }
        const page=result.page;
        output.append(el('p',page?`${page.total? page.offset+1:0}–${page.offset+result.rows.length} of ${page.total} saved rows. Pages share this detached snapshot. Refresh explicitly after another writer changes the database.`:`${result.rows.length} saved rows. Refresh explicitly after another writer changes the database.`),table);
        if(page){const nav=el('nav');nav.setAttribute('aria-label','Statement pages');
          for(const [label,cursor] of [['Previous saved page',page.previous],['Next saved page',page.next]])button(nav,label,disabled || cursor===null,()=>run('application.reportPage',{snapshot:page.snapshot,cursor}));output.append(nav);}
        if(!result.rows.length)output.append(el('p','No saved rows for these boundaries.'));
      }else output.append(el('p','Choose boundaries and show saved stock. Changes to forms clear the previous report.'));
    }
  }
  download.addEventListener('click',()=>{
    const result=state?.report;
    if(download.hidden || busy || blocked() || options.visible?.()===false || result?.report!==selected)return;
    const {report,view,at,start,end,columns,rows,page,periodicity,filters}=result;
    // Only the detached, displayed result and its public pagination numbers.
    // Never export the page cursor, setup ticket or document-open grant.
    const data={report,view,at,start,end,columns,rows:rows.map(row=>row.map(cell=>
      cell.type==='Catalog' || cell.type==='Document' ? cell.text :
        cell.type==='Date' ? cell.ticks : cell.value)),
      ...(page ? {periodicity,filters,page:{offset:page.offset,total:page.total}} : {})};
    try{options.download(report+'-stock.json',JSON.stringify(data,null,2)+'\n');}
    catch{localError='Report download failed.';paint();}
  });
  show.addEventListener('click',()=>{
    if(busy || blocked() || !state)return;
    const report=state.reports.find(r=>r.id===selected),ranged=['Turnovers','BalanceAndTurnovers'].includes(report.view);
    const value=field=>field.value.length===16?field.value+':00':field.value;
    const params={report:selected,at:report.view==='Balance'?value(at.field):null,start:ranged?value(start.field):null,end:ranged?value(end.field):null,
      ...(statement(report)?{periodicity:period.value,setup:state.reportSetup?.ticket}:{})};
    if(!validReportRequest(params,state)){localError='Enter valid whole-second boundaries; the start must not exceed the end. Statements support 1900–2099 and require prepared filters.';paint();return;}
    run('application.report',params);
  });
  return {update(next){state=next;paint();},pending:()=>busy};
}

return {validReportRequest, validRecorderRequest, validReportAction, validateReports, validateReportReply, reportCellText, createReportPanel};
})();
const __configurationInputs = (() => {
const {FormError, validateScalar, validateSnapshot, typedInput, scalarEqual, scalarText, LIMITS} = __formClient;

const INPUT_CAPABILITY = 'yadinassi-owned-input/1';
const keys = (v,names) => v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).sort().join() === [...names].sort().join();
const token = v => typeof v === 'string' && /^[0-9a-f]{32}$/.test(v);
const text = (v,max) => typeof v === 'string' && (max === undefined || [...v].length <= max) &&
  !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(v) && !/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(v);
const scalar = value => {
  validateScalar(value);
  if (!['String','Number','Boolean','Date'].includes(value.type)) throw new FormError('transport');
};
/** Reuse the closed form scalar editor contract, without adding a real control. */
function inputField(input) {
  scalar(input.value);
  const boolean = input.value.type === 'Boolean';
  if (boolean && (!keys(input.editor,['kind']) || input.editor.kind !== 'boolean')) throw new FormError('transport');
  const field = {name:'Input',kind:'field',title:'Value',visible:true,enabled:true,readOnly:false,
    view:boolean ? 'checkbox' : 'input',value:input.value,...(boolean ? {} : {editor:input.editor})};
  validateSnapshot({kind:'form',revision:0,lifecycle:'open',title:'Input',uncertain:false,items:[field],messages:[]});
  return field;
}
function validateInputs(result, sessions, dialogOwners, dialogTickets) {
  const owners = new Set(), tickets = new Set();
  if (result.inputCapability !== INPUT_CAPABILITY || !Array.isArray(result.inputs) || result.inputs.length > 8 ||
      !Object.hasOwn(result,'updates') && result.inputs.length) throw new FormError('transport');
  for (const input of result.inputs) {
    const fields = input?.kind === 'input' ? ['ticket','owner','kind','title','text','value','editor']
      : ['ticket','owner','kind','title','choices','initial'];
    if (!keys(input,fields) || !['input','choice'].includes(input.kind) || !token(input.ticket) ||
        tickets.has(input.ticket) || dialogTickets.has(input.ticket) || !sessions.has(input.owner) ||
        owners.has(input.owner) || dialogOwners.has(input.owner) || !text(input.title) ||
        result.state.choice?.session === input.owner || result.state.entries.find(e => e.id === result.state.sessions.find(s => s.id === input.owner).entry).kind === 'posting-document') throw new FormError('transport');
    if (input.kind === 'input') {
      if (!text(input.text)) throw new FormError('transport');
      inputField(input);
    } else {
      if (!Array.isArray(input.choices)) throw new FormError('transport');
      const choices = new Set();
      for (const row of input.choices) {
        if (!keys(row,['choice','value','presentation']) || !token(row.choice) || choices.has(row.choice) || !text(row.presentation,LIMITS.bytes)) throw new FormError('transport');
        scalar(row.value); choices.add(row.choice);
      }
      if (input.initial !== null && !choices.has(input.initial)) throw new FormError('transport');
    }
    owners.add(input.owner); tickets.add(input.ticket);
  }
  return owners;
}
function validInputAnswer(params, inputs) {
  const input = inputs.find(value => value.owner === params?.session && value.ticket === params?.ticket);
  if (!input) return false;
  if (params.action === 'cancel') return keys(params,['session','ticket','action']);
  if (params.action === 'choose') return input.kind === 'choice' && keys(params,['session','ticket','action','choice']) && input.choices.some(row => row.choice === params.choice);
  if (params.action !== 'accept' || input.kind !== 'input' || !keys(params,['session','ticket','action','value'])) return false;
  try {
    scalar(params.value);
    const field = inputField(input);
    if (params.value.type !== input.value.type) return false;
    // Reuse qualifier parsing for strings/numbers/booleans. Dates are checked
    // by the same editor validation without a timezone-dependent conversion.
    if (params.value.type === 'Date') { inputField({...input,value:params.value}); return scalarEqual(typedInput(field,scalarText(params.value,input.editor)),params.value); }
    return scalarEqual(typedInput(field,params.value.value),params.value);
  } catch { return false; }
}

return {INPUT_CAPABILITY, inputField, validateInputs, validInputAnswer};
})();
const __configurationClient = (() => {
const {validReportRequest, validReportAction, validRecorderRequest, validateReports, validateReportReply} = __configurationReports;
const {INPUT_CAPABILITY, validateInputs, validInputAnswer} = __configurationInputs;
const {FormError, validateSnapshot, PROTOCOL : FORM_PROTOCOL} = __formClient;

const APPLICATION_PROTOCOL = 'yadinassi-configuration-app/3';
const DIALOG_CAPABILITY = 'yadinassi-owned-dialog/1';
const keys = (value, expected) => value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).sort().join() === [...expected].sort().join();
const integer = value => Number.isSafeInteger(value) && value > 0;
const text = (value, max) => typeof value === 'string' && (max === undefined || value.length <= max * 2 && [...value].length <= max) &&
  !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(value);
const recordFilters = (value,document) => {
  if(!keys(value,['deletion','posting','dateFrom','dateTo','descending'])||
      !['all','marked','unmarked'].includes(value.deletion)||!['all','posted','unposted'].includes(value.posting)||typeof value.descending!=='boolean')return false;
  const date=value=>{
    if(value==='')return true;
    if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return false;
    const [y,m,d]=value.split('-').map(Number);
    const leap=y%4===0&&(y%100!==0||y%400===0);
    return y>=1&&m>=1&&m<=12&&d>=1&&d<=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][m-1];
  };
  return date(value.dateFrom)&&date(value.dateTo)&&(!value.dateFrom||!value.dateTo||value.dateFrom<=value.dateTo)&&
    (document||value.posting==='all'&&value.dateFrom===''&&value.dateTo==='')&&
    (value.deletion!=='all'||value.posting!=='all'||value.dateFrom!==''||value.dateTo!==''||value.descending);
};
const sessionId = value => typeof value === 'string' && /^form-[1-9][0-9]*$/.test(value);
const recordKey = value => typeof value === 'string' && /^record-[1-9][0-9]{0,8}$/.test(value);
const errors = ['closed','outcome_unknown','capacity','form_capacity','open_failed','retired_session','forms_open',
  'catalog_unavailable','catalog_limit','report_unavailable','report_busy','invalid_record','object_required','save_recovery_required',
  'startup_cancelled','startup_failed','exit_cancelled','reference_refused','owned_child_open','completion_failed','dialog_pending','dialog_refused','dialog_retired','input_pending','input_refused','input_retired','input_stale'];
const opaque = value => typeof value === 'string' && /^[0-9a-f]{32}$/.test(value);
const locator = value => text(value.control,128) && value.control.length > 0 &&
  (value.row === null && value.column === null || Number.isSafeInteger(value.row) && value.row >= 1 && text(value.column,128) && value.column.length > 0);
function referenceNavigation(choice) {
  if (!Object.hasOwn(choice,'navigation')) return choice.error !== 'snapshot_limit';
  const n=choice.navigation;
  if(n===null)return choice.error==='snapshot_limit'&&choice.rows.length===0;
  if(!keys(n,['page','pages','total','previous','next','query'])||choice.error!==null||
      !Number.isSafeInteger(n.total)||n.total<0||!integer(n.page)||!integer(n.pages)||
      n.pages!==Math.max(1,Math.ceil(n.total/32))||n.page>n.pages||!text(n.query,128)||
      choice.rows.length!==Math.min(32,Math.max(0,n.total-(n.page-1)*32)))return false;
  for(const [key,absent] of [['previous',n.page===1],['next',n.page===n.pages]]){
    if(absent?n[key]!==null:typeof n[key]!=='string'||!/^reference-page-[0-9a-f]{32}$/.test(n[key]))return false;
  }
  return n.previous===null||n.previous!==n.next;
}
function referenceAction(action, state, session) {
  if (!Object.hasOwn(state || {}, 'choice') || !state.sessions.some(value => value.id === session)) return false;
  if (['begin','clear'].includes(action?.action))
    return state.choice === null && keys(action,['action','control','row','column']) && locator(action);
  if (state.choice?.session !== session || action?.ticket !== state.choice.ticket) return false;
  if (action.action === 'cancel') return keys(action,['action','ticket']);
  if (action.action === 'filter') return keys(action,['action','ticket','code']) && text(action.code,64);
  if (action.action === 'search') return Object.hasOwn(state.choice,'navigation')&&keys(action,['action','ticket','query'])&&text(action.query,128);
  if (action.action === 'page') return keys(action,['action','ticket','cursor'])&&state.choice.navigation&&
    action.cursor!==null&&[state.choice.navigation.previous,state.choice.navigation.next].includes(action.cursor);
  return action.action === 'apply' && keys(action,['action','ticket','choice']) && opaque(action.choice) &&
    state.choice.error === null && state.choice.rows.some(row => row.choice === action.choice);
}
function validateApplicationReply(reply, request, previous) {
  if (!keys(reply,['jsonrpc','id','result']) || reply.jsonrpc !== '2.0' || reply.id !== request.id) throw new FormError('transport');
  const result = reply.result, state = result?.state;
  const ownedResults = Object.hasOwn(result || {}, 'updates');
  const dialogCapability = Object.hasOwn(result || {}, 'dialogCapability');
  const inputCapability = Object.hasOwn(result || {}, 'inputCapability');
  const shape = ['kind','title','entries','sessions','active','uncertain','catalog','lifecycle','messages','exitWarning'];
  if (state && Object.hasOwn(state,'choice')) shape.push('choice');
  if (state && Object.hasOwn(state,'posting')) shape.push('posting');
  if (state && Object.hasOwn(state,'reports')) shape.push('reports','report');
  if (state && Object.hasOwn(state,'reportSetup')) shape.push('reportSetup');
  if (!keys(result,['protocol','state','error','session','form',...(ownedResults ? ['updates'] : []),...(dialogCapability ? ['dialogCapability','dialogs'] : []),...(inputCapability ? ['inputCapability','inputs'] : [])]) || result.protocol !== APPLICATION_PROTOCOL ||
      !(result.error === null || errors.includes(result.error)) || !(result.session === null || sessionId(result.session)) ||
      !keys(state,shape) || !['application','closed'].includes(state.kind) ||
      !['forms','prepared','starting','running','before_exit','exiting','cancelled','failed','closed'].includes(state.lifecycle) ||
      !Array.isArray(state.messages) || state.messages.length > 64 || state.messages.some(message => !text(message,4096)) || !text(state.exitWarning,4096) ||
      !text(state.title,1024) || typeof state.uncertain !== 'boolean' ||
      !Array.isArray(state.entries) || !state.entries.length || state.entries.length > 64 ||
      !Array.isArray(state.sessions) || state.sessions.length > 8) throw new FormError('transport');
  validateReports(state,previous);
  validateReportReply(result,request,previous);
  const entries = new Set(), sessions = new Set();
  for (const entry of state.entries) {
    if (!keys(entry,['id','title','kind']) || !integer(entry.id) || entries.has(entry.id) || !text(entry.title,1024) ||
        !['form','owned-form','catalog-object','document-object','posting-document'].includes(entry.kind)) throw new FormError('transport');
    entries.add(entry.id);
  }
  if (previous && Object.hasOwn(previous,'posting') !== Object.hasOwn(state,'posting')) throw new FormError('transport');
  if (previous && Object.hasOwn(previous,'choice') !== Object.hasOwn(state,'choice')) throw new FormError('transport');
  if (previous && JSON.stringify(state.entries) !== JSON.stringify(previous.entries)) throw new FormError('transport');
  if (state.catalog !== null) {
    const catalog = state.catalog;
    if (!keys(catalog,['entry','version','rows',...(Object.hasOwn(catalog,'navigation')?['navigation']:[])]) || !state.entries.some(e => e.id === catalog.entry && ['catalog-object','document-object','posting-document'].includes(e.kind)) ||
        !Number.isSafeInteger(catalog.version) || catalog.version < 0 || catalog.version > Number.MAX_SAFE_INTEGER ||
        !Array.isArray(catalog.rows) || catalog.rows.length > 256) throw new FormError('transport');
    const kind = state.entries.find(entry => entry.id === catalog.entry).kind;
    if (Object.hasOwn(catalog,'navigation')) {
      const n=catalog.navigation, doc=['document-object','posting-document'].includes(kind);
      const cursor=v=>typeof v==='string'&&/^records-page-[0-9a-f]{32}$/.test(v);
      if (!keys(n,['snapshot','page','pages','total','query','order','previous','next',...(Object.hasOwn(n,'filters')?['filters']:[])]) ||
          (Object.hasOwn(n,'filters')&&!recordFilters(n.filters,doc)) ||
          typeof n.snapshot!=='string'||!/^records-[0-9a-f]{32}-[1-9][0-9]{0,15}$/.test(n.snapshot)||Number(n.snapshot.split('-').at(-1))>Number.MAX_SAFE_INTEGER||
          !integer(n.page)||!integer(n.pages)||!Number.isSafeInteger(n.total)||n.total<0||
          n.pages!==Math.max(1,Math.ceil(n.total/50))||n.page>n.pages||!text(n.query,128)||
          !(doc?['date','number']:['code','description']).includes(n.order)||
          !(n.page===1?n.previous===null:cursor(n.previous))||
          !(n.page===n.pages?n.next===null:cursor(n.next))||(n.previous!==null&&n.previous===n.next)||
          catalog.rows.length!==Math.min(50,Math.max(0,n.total-(n.page-1)*50))) throw new FormError('transport');
    }

    const seen = new Set(), document = ['document-object','posting-document'].includes(kind), posting = kind === 'posting-document';
    for (const row of catalog.rows) {
      const fields = posting ? ['key','number','date','deletionMark','posted'] : document ? ['key','number','date','deletionMark'] : ['key','code','description','deletionMark'];
      if (posting && typeof row.posted !== 'boolean') throw new FormError('transport');
      if (!keys(row,fields) || !recordKey(row.key) || seen.has(row.key) || typeof row.deletionMark !== 'boolean' ||
          (document ? !text(row.number,9) || typeof row.date !== 'string' || !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(row.date)
                    : !text(row.code,1024) || !text(row.description,1024))) throw new FormError('transport');
      seen.add(row.key);
    }
    if (previous?.catalog?.entry === catalog.entry && catalog.version < previous.catalog.version) throw new FormError('transport');
  }
  for (const session of state.sessions) {
    if (!keys(session,['id','entry','title',...(ownedResults ? ['owner','blocked'] : [])]) || !sessionId(session.id) || sessions.has(session.id) ||
        !entries.has(session.entry) || !text(session.title,1024)) throw new FormError('transport');
    if (state.entries.find(value => value.id === session.entry).kind === 'owned-form' && (!ownedResults || session.owner === null)) throw new FormError('transport');
    const old = previous?.sessions.find(value => value.id === session.id);
    if (old && (old.entry !== session.entry || Object.hasOwn(old,'owner') !== ownedResults || ownedResults && old.owner !== session.owner)) throw new FormError('transport');
    if (ownedResults && (!(session.owner === null || sessionId(session.owner)) || typeof session.blocked !== 'boolean')) throw new FormError('transport');
    sessions.add(session.id);
  }
  const dialogOwners = new Set(), dialogTickets = new Set();
  if (dialogCapability) {
    if (result.dialogCapability !== DIALOG_CAPABILITY || !Array.isArray(result.dialogs) || result.dialogs.length > 8 ||
        !ownedResults && result.dialogs.length) throw new FormError('transport');
    for (const dialog of result.dialogs) {
      if (!keys(dialog,['ticket','owner','kind','title','text','choices']) || !opaque(dialog.ticket) || dialogTickets.has(dialog.ticket) ||
          !sessions.has(dialog.owner) || dialogOwners.has(dialog.owner) || !['question','warning'].includes(dialog.kind) ||
          !text(dialog.title) || !text(dialog.text) || /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(dialog.title + dialog.text) ||
          !(dialog.kind === 'warning' ? JSON.stringify(dialog.choices) === '["dismiss"]'
            : ['["ok"]','["ok","cancel"]','["yes","no"]','["yes","no","cancel"]'].includes(JSON.stringify(dialog.choices))) ||
          state.entries.find(e => e.id === state.sessions.find(s => s.id === dialog.owner).entry).kind === 'posting-document' ||
          state.choice?.session === dialog.owner) throw new FormError('transport');
      dialogOwners.add(dialog.owner); dialogTickets.add(dialog.ticket);
    }
  }
  const inputOwners = inputCapability ? validateInputs(result,sessions,dialogOwners,dialogTickets) : new Set();
  if (ownedResults) {
    const nodes = new Map(state.sessions.map(value => [value.id,value]));
    for (const session of state.sessions) {
      const children = state.sessions.filter(value => value.owner === session.id);
      if (children.length > 1 || children.length && (dialogOwners.has(session.id) || inputOwners.has(session.id)) || session.blocked !== (children.length === 1 || dialogOwners.has(session.id) || inputOwners.has(session.id))) throw new FormError('transport');
      const visited = new Set([session.id]); let owner = session.owner;
      if (owner !== null && !['form','owned-form'].includes(state.entries.find(value => value.id === session.entry).kind)) throw new FormError('transport');
      while (owner !== null) {
        const parent = nodes.get(owner);
        if (!parent || visited.has(owner) || state.entries.find(value => value.id === parent.entry).kind === 'posting-document') throw new FormError('transport');
        visited.add(owner); owner = parent.owner;
      }
    }
    if (!Array.isArray(result.updates) || result.updates.length > 8) throw new FormError('transport');
    const updated = new Set();
    for (const update of result.updates) {
      const prior = previous?.sessions.find(value => value.id === update?.session);
      if (!keys(update,['session','form']) || !sessions.has(update.session) || update.session === result.session || updated.has(update.session) ||
          !prior?.blocked || !previous.sessions.some(value => value.owner === update.session && !sessions.has(value.id))) throw new FormError('transport');
      const nested = update.form;
      if (!keys(nested,['jsonrpc','id','result']) || nested.jsonrpc !== '2.0' || nested.id !== 1 ||
          !keys(nested.result,['protocol','state','error']) || nested.result.protocol !== FORM_PROTOCOL ||
          ![null,'event_failed','outcome_unknown'].includes(nested.result.error)) throw new FormError('transport');
      validateSnapshot(nested.result.state);
      if (nested.result.state.kind === 'closed') throw new FormError('transport');
      updated.add(update.session);
    }
  }
  if (!(state.active === null || sessions.has(state.active)) || state.kind === 'closed' && sessions.size) throw new FormError('transport');
  if (Object.hasOwn(state,'choice') && state.choice !== null) {
    const choice = state.choice;
    if (!keys(choice,['session','ticket','control','row','column','title','code','rows','error',...(Object.hasOwn(choice,'navigation')?['navigation']:[])]) ||
        !sessions.has(choice.session) || !opaque(choice.ticket) || !locator(choice) || !text(choice.title,1024) || !text(choice.code,64) ||
        ![null,'too_many_matches','snapshot_limit'].includes(choice.error) || !Array.isArray(choice.rows) || choice.rows.length > 32 ||
        choice.error !== null && choice.rows.length || !referenceNavigation(choice)) throw new FormError('transport');
    const tokens = new Set();
    for (const row of choice.rows) {
      if (!keys(row,['choice','code','description']) || !opaque(row.choice) || tokens.has(row.choice) ||
          !text(row.code,64) || !text(row.description,1024)) throw new FormError('transport');
      tokens.add(row.choice);
    }
  }
  if (Object.hasOwn(state,'posting')) {
    if (!Array.isArray(state.posting) || state.posting.length > 8) throw new FormError('transport');
    const owners = new Set();
    for (const item of state.posting) {
      if (!keys(item,['session','state','error','posted']) || !sessions.has(item.session) || owners.has(item.session) ||
          !['new','unchanged','saved','committed','uncertain','rejected'].includes(item.state) ||
          ![null,'refresh_required','outcome_unknown','operation_refused'].includes(item.error) || (['uncertain','committed'].includes(item.state) ? item.posted !== null : typeof item.posted !== 'boolean')) throw new FormError('transport');
      owners.add(item.session);
    }
  }
  if (['application.form','application.reference','application.refreshPosting','application.discardPosting','application.answerDialog','application.answerInput'].includes(request.method) && result.session !== request.params.session) throw new FormError('transport');
  if (result.form !== null) {
    const nested = result.form;
    if (!['application.form','application.open','application.openRecord','application.openRecorder','application.hello','application.reference','application.refreshPosting','application.answerDialog','application.answerInput'].includes(request.method) || !result.session ||
        !keys(nested,['jsonrpc','id','result']) || nested.jsonrpc !== '2.0' || !integer(nested.id) ||
        request.method === 'application.form' && nested.id !== request.params.request.id ||
        ['application.reference','application.refreshPosting','application.answerDialog','application.answerInput'].includes(request.method) && nested.id !== 1 ||
        !keys(nested.result,['protocol','state','error']) || nested.result.protocol !== FORM_PROTOCOL ||
        !(nested.result.error === null || ['invalid_request','stale_revision','event_failed','closed','outcome_unknown','busy','request_limit','reference_refused'].includes(nested.result.error))) throw new FormError('transport');
    validateSnapshot(nested.result.state);
    if ((nested.result.state.kind === 'closed') === sessions.has(result.session)) throw new FormError('transport');
  } else if (['application.form','application.reference','application.refreshPosting','application.answerDialog','application.answerInput'].includes(request.method) && result.error === null) throw new FormError('transport');
  if (request.method === 'application.discardPosting' && result.error === null && sessions.has(result.session)) throw new FormError('transport');
  if (['application.open','application.openRecord','application.openRecorder'].includes(request.method) && result.error === null && !sessions.has(result.session)) throw new FormError('transport');
  return result;
}
class ApplicationClient {
  constructor(exchange, changed = () => {}, failed = () => {}) {
    this.exchange = exchange; this.changed = changed; this.failed = failed; this.state = null;
    this.formRevisions = new Map(); this.catalogVersions = new Map(); this.retired = new Set(); this.id = 0; this.pending = 0; this.terminal = false; this.tail = Promise.resolve();
    this.ownedResults = null; this.dialogCapability = null; this.dialogs = []; this.retiredDialogs = new Set();
    this.semanticUnknown = false; this.recoveryReadAccepted = false;
    this.inputCapability = null; this.inputs = []; this.retiredInputs = new Set();
  }
  lock() { if (!this.terminal) { this.terminal = true; this.failed(); } }
  recoveryRead(method,params) {
    const safe=method==='application.hello'||method==='application.form'&&['form.hello','form.snapshot'].includes(params?.request?.method);
    if(!safe||this.semanticUnknown)throw new FormError('transport');
    return this.request(method,params,true);
  }
  finishReadRecovery() {
    if(!this.recoveryReadAccepted||this.pending||this.semanticUnknown||this.state?.uncertain||this.state?.posting?.some(p=>['uncertain','committed'].includes(p.state)))throw new FormError('transport');
    this.terminal=false;this.recoveryReadAccepted=false;
  }
  request(method, params, readRecovery=false) {
    if(readRecovery){
      this.recoveryReadAccepted=false;
      if(!(method==='application.hello'||method==='application.form'&&['form.hello','form.snapshot'].includes(params?.request?.method)))throw new FormError('transport');
    }
    this.pending++;
    const operation = this.tail.then(async () => {
      if (this.terminal&&!readRecovery || this.semanticUnknown || this.state?.kind === 'closed') throw new FormError('transport');
      if (['application.open','application.openRecord','application.openRecorder'].includes(method) && this.state?.entries.some(entry => entry.id === params?.entry && entry.kind === 'owned-form')) {
        const error = new FormError('open_failed'); error.preDispatch = true; throw error;
      }
      // A modal that arrived after an intent was queued must stop that older
      // business intent too. Read-only reconciliation is still allowed.
      if ((this.dialogs.length || this.inputs.length) && (['application.open','application.openRecord','application.openRecorder','application.close','application.reference','application.refreshPosting','application.discardPosting','application.report','application.reportSetup','application.reportPage','application.catalogPage','application.catalogFilter'].includes(method) ||
          method === 'application.form' && !['form.hello','form.snapshot'].includes(params.request?.method))) {
        const error = new FormError(this.inputs.length ? 'input_pending' : 'dialog_pending'); error.preDispatch = true; throw error;
      }
      if (this.state?.sessions.some(value => value.id === params?.session && value.blocked) &&
          (method === 'application.reference' || method === 'application.refreshPosting' || method === 'application.discardPosting' ||
           method === 'application.form' && !['form.hello','form.snapshot'].includes(params.request?.method))) {
        const error = new FormError(this.inputs.some(d => d.owner === params.session) ? 'input_pending' : this.dialogs.some(d => d.owner === params.session) ? 'dialog_pending' : 'owned_child_open'); error.preDispatch = true; throw error;
      }
      if (method === 'application.openRecorder' && !validRecorderRequest(params,this.state) || method === 'application.report' && !validReportRequest(params,this.state) ||
          ['application.reportSetup','application.reportPage'].includes(method) && !validReportAction(method,params,this.state)) {
        const error=new FormError('unavailable'); error.preDispatch=true; throw error;
      }
      if (['application.catalogPage','application.catalogFilter'].includes(method)) {
        const c=this.state?.catalog,n=c?.navigation,isPage=method==='application.catalogPage';
        if (!n||!keys(params,isPage?['entry','snapshot','cursor']:['entry','snapshot','query','order',...(Object.hasOwn(params,'filters')?['filters']:[])])||
            (!isPage&&Object.hasOwn(params,'filters')&&!recordFilters(params.filters,this.state.entries.find(e=>e.id===c.entry).kind!=='catalog-object'))||
            params.entry!==c.entry||params.snapshot!==n.snapshot||
            (isPage?![n.previous,n.next].includes(params.cursor)||params.cursor===null:
              !text(params.query,128)||!(this.state.entries.find(e=>e.id===c.entry).kind==='catalog-object'?['code','description']:['date','number']).includes(params.order))) {
          const error=new FormError('catalog_unavailable');error.preDispatch=true;throw error;
        }
      }
      if (method === 'application.reference' && (!keys(params,['session','revision','action']) ||
          !Number.isInteger(params.revision) || params.revision < 0 || params.revision > Number.MAX_SAFE_INTEGER ||
          !referenceAction(params.action,this.state,params.session))) {
        const error = new FormError('reference_refused'); error.preDispatch = true; throw error;
      }
      if (['application.refreshPosting','application.discardPosting'].includes(method) && (!keys(params,['session']) ||
          !this.state?.posting?.some(item => item.session === params.session && item.state ===
            (method === 'application.refreshPosting' ? 'committed' : 'uncertain')))) {
        const error = new FormError('unavailable'); error.preDispatch = true; throw error;
      }
      if (method === 'application.answerDialog' && (!keys(params,['session','ticket','answer']) ||
          !this.dialogs.some(d => d.owner === params.session && d.ticket === params.ticket && d.choices.includes(params.answer)))) {
        const error = new FormError('dialog_refused'); error.preDispatch = true; throw error;
      }
      if (method === 'application.answerInput' && !validInputAnswer(params,this.inputs)) {
        const error = new FormError('input_refused'); error.preDispatch = true; throw error;
      }
      const request = {jsonrpc:'2.0',id:++this.id,method,params}; let result;
      try {
        if (!Number.isSafeInteger(this.id)) throw new FormError('transport');
        result = validateApplicationReply(await this.exchange(request),request,this.state);
        const negotiated = Object.hasOwn(result,'dialogCapability');
        if (method === 'application.hello' && negotiated !== (params?.dialogCapability === DIALOG_CAPABILITY) ||
            this.dialogCapability !== null && this.dialogCapability !== negotiated) throw new FormError('transport');
        const nextDialogs = result.dialogs || [];
        for (const dialog of nextDialogs) {
          const previous = this.dialogs.find(d => d.ticket === dialog.ticket);
          if (this.retiredDialogs.has(dialog.ticket) || previous && ['owner','kind','title','text','choices'].some(key => JSON.stringify(previous[key]) !== JSON.stringify(dialog[key]))) throw new FormError('transport');
        }
        for (const dialog of this.dialogs) if (!nextDialogs.some(d => d.ticket === dialog.ticket)) this.retiredDialogs.add(dialog.ticket);
        const inputNegotiated = Object.hasOwn(result,'inputCapability');
        if (method === 'application.hello' && inputNegotiated !== (params?.inputCapability === INPUT_CAPABILITY) ||
            this.inputCapability !== null && this.inputCapability !== inputNegotiated) throw new FormError('transport');
        const nextInputs = result.inputs || [];
        for (const input of nextInputs) {
          const previous = this.inputs.find(value => value.ticket === input.ticket);
          if (this.retiredInputs.has(input.ticket) || previous && JSON.stringify(previous) !== JSON.stringify(input)) throw new FormError('transport');
        }
        for (const input of this.inputs) if (!nextInputs.some(value => value.ticket === input.ticket)) this.retiredInputs.add(input.ticket);
        const owned = Object.hasOwn(result,'updates');
        if (this.ownedResults !== null && this.ownedResults !== owned) throw new FormError('transport');
        if (result.state.catalog) {
          const {entry,version} = result.state.catalog;
          if (version < (this.catalogVersions.get(entry) ?? 0)) throw new FormError('transport');
          this.catalogVersions.set(entry,version);
        }
        for (const session of result.state.sessions) if (this.retired.has(session.id)) throw new FormError('transport');
        for (const session of this.state?.sessions || []) if (!result.state.sessions.some(value => value.id === session.id)) this.retired.add(session.id);
        if (result.form !== null) {
          const revision = result.form.result.state.revision;
          if (revision < (this.formRevisions.get(result.session) ?? 0)) throw new FormError('transport');
          this.formRevisions.set(result.session,revision);
        }
        for (const update of result.updates || []) {
          const revision = update.form.result.state.revision;
          if (this.retired.has(update.session) || revision < (this.formRevisions.get(update.session) ?? 0)) throw new FormError('transport');
          this.formRevisions.set(update.session,revision);
        }
        this.ownedResults = owned; this.dialogCapability = negotiated; this.dialogs = nextDialogs; this.inputCapability = inputNegotiated; this.inputs = nextInputs;
      } catch (error) { if (error?.preDispatch === true) throw error; this.lock(); throw new FormError('transport'); }
      this.state = result.state;
      if (this.state.uncertain) { this.semanticUnknown=true; this.lock(); throw new FormError('transport'); }
      if(readRecovery)this.recoveryReadAccepted=true;
      this.changed(result,request); return result;
    });
    this.tail = operation.catch(() => {});
    return operation.finally(() => { this.pending--; });
  }
  async reference(session, revision, action) {
    const result = await this.request('application.reference',{session,revision,action});
    if (!result.form) { this.lock(); throw new FormError('transport'); }
    return result.form;
  }
  async form(session, request, readRecovery=false) {
    const result = await (readRecovery?this.recoveryRead('application.form',{session,request}):this.request('application.form',{session,request}));
    // A queued child opening can fail while the originating form event has a
    // valid authoritative reply. Keep that parent snapshot; never replay it.
    if (!result.form) { this.lock(); throw new FormError('transport'); }
    return result.form;
  }
}

return {APPLICATION_PROTOCOL, DIALOG_CAPABILITY, validateApplicationReply, ApplicationClient};
})();
const __configurationApp = (() => {
const {createReportPanel} = __configurationReports;
const {INPUT_CAPABILITY, inputField, validInputAnswer} = __configurationInputs;
const {FormError, createTransport, takeSessionCapability, scalarText, inputHint, typedInput} = __formClient;
const {mountForm} = __formApp;
const {createBrowserHost, documentInstance} = __browserAttachment;
const {APPLICATION_PROTOCOL, DIALOG_CAPABILITY, ApplicationClient} = __configurationClient;

function mountApplication(environment, root, exchange = null) {
  let destroyed = false, recovering = false;
  const demoRecovery = typeof exchange?.recover === 'function';
  const browserHost = exchange ? null : createBrowserHost(environment, root);
  root = browserHost?.content || root;
  const instance = browserHost?.instance || documentInstance(environment);
  const document = environment.document;
  const demoLabels={'Configuration forms':'Документы и регистры','New document':'Создать документ','New record':'Создать запись','Open selected':'Открыть','Refresh records':'Обновить','Select':'Выбрать','Number':'Номер','Date':'Дата','Deletion mark':'Пометка удаления','Posted':'Проведён','Code':'Код','Description':'Наименование','Close application':'Закрыть приложение','Stock reports':'Регистр накопления: Остатки товаров','Show saved stock':'Показать записи','Download displayed report (JSON)':'Скачать показанные записи (JSON)','Download displayed page (JSON)':'Скачать показанную страницу (JSON)','Report download failed.':'Не удалось скачать отчёт.','Stock Movements':'Движения','Stock Balance':'Остатки','Stock Turnovers':'Обороты','Stock BalanceAndTurnovers':'Остатки и обороты','Period':'Период','Recorder':'Регистратор','LineNumber':'Номер строки','RecordType':'Вид движения','Active':'Активность','Product':'Номенклатура','Warehouse':'Склад','Quantity':'Количество','Amount':'Сумма','Unit':'Единица','State':'Состояние','Prepare statement':'Настроить отбор','Previous saved page':'Предыдущая страница','Next saved page':'Следующая страница','Read-only saved database state. Unsaved form edits are not included. No movement or total can be edited here.':'Движения только для чтения. Для изменения откройте документ-регистратор. Несохранённые изменения форм не включены.'};
  const localize=text=>demoRecovery?(demoLabels[text]??text):text;
  let businessView='documents';

  const el = (tag, text = '') => { const node = document.createElement(tag); node.textContent = localize(text); return node; };
  const shell = el('main'), title = el('h1','Configuration forms'), toolbar = el('nav'), entries = el('nav'), tabs = el('nav'), panels = el('div');
  const workarea = el('div'), catalogPanel = el('section'); workarea.className = 'configuration-workarea';
  panels.className = 'configuration-form-panels';
  catalogPanel.className = 'configuration-catalog'; catalogPanel.setAttribute('aria-label','Catalog records'); catalogPanel.hidden = true;
  const technical=el('details'),technicalTitle=el('summary','Технические примеры'),technicalEntries=el('nav');technicalEntries.setAttribute('aria-label','Технические формы');technical.append(technicalTitle,technicalEntries);technical.hidden=!demoRecovery;
  shell.className = 'configuration-app'; entries.setAttribute('aria-label','Declared forms'); tabs.setAttribute('aria-label','Open forms');
  const reportPanel=el('section');
  const download=typeof environment.URL?.createObjectURL==='function' && typeof environment.Blob==='function'
    ? (filename,body)=>{
      const url=environment.URL.createObjectURL(new environment.Blob([body],{type:'application/json'}));
      const link=el('a');link.href=url;link.download=filename;link.hidden=true;
      try{reportPanel.append(link);link.click();}
      finally{link.remove();environment.setTimeout(()=>environment.URL.revokeObjectURL(url),0);}
    } : null;
  const reportView=createReportPanel(document,reportPanel,params=>perform('application.report',params),
    ()=>Boolean(!client || client.pending || client.terminal || client.state?.kind==='closed' || client.state?.uncertain || client.state?.choice || dialogModal() || client.state?.posting?.some(p=>['uncertain','committed'].includes(p.state))),
    (method,params)=>perform(method,params),{localize,download,openRecorder:recorder=>openRecorder(recorder),visible:()=>!demoRecovery||businessView==='register'});
  const postingPanel = el('section'); postingPanel.setAttribute('aria-label','Posting operation');
  const notice = el('p'); notice.setAttribute('role','status');
  const applicationMessages = el('section'), exitWarning = el('p');
  applicationMessages.setAttribute('aria-label','Application messages'); applicationMessages.setAttribute('aria-live','polite');
  exitWarning.setAttribute('role','status');
  const mounts = new Map(), openings = new Map(); let active = null, openToken = 0, status = '', navigation = 0, client;
  const intents = new Map();
  let dialogBusy = false, dialogTicket = null, dialogReturn = null;
  const dialog = el('section'), dialogTitle = el('h2'), dialogText = el('p'), dialogStatus = el('p'), dialogActions = el('div');
  dialog.className = 'configuration-dialog'; dialog.hidden = true; dialog.setAttribute('role','dialog');
  dialogTitle.id = `question-title-${instance}`; dialog.setAttribute('aria-labelledby',dialogTitle.id);
  dialogText.id = `question-text-${instance}`; dialog.setAttribute('aria-describedby',dialogText.id);
  dialogStatus.setAttribute('role','status'); dialogActions.className = 'dialog-commands';
  dialog.append(dialogTitle,dialogText,dialogStatus,dialogActions);
  const dialogModal = () => Boolean((client?.dialogs?.length || client?.inputs?.length) && !client.terminal);
  let inputBusy = false, inputTicket = null, inputReturn = null, inputControl = null, inputSelected = null, inputRows = [], inputError = '', inputNeedsFocus = false, inputInitialText = null;
  const inputDialog = el('section'), inputTitle = el('h2'), inputText = el('p'), inputStatus = el('p'), inputBody = el('div'), inputActions = el('div');
  inputDialog.className = 'configuration-dialog configuration-value-input'; inputDialog.hidden = true; inputDialog.setAttribute('role','dialog');
  inputTitle.id = `input-title-${instance}`; inputStatus.id = `input-status-${instance}`;
  inputDialog.setAttribute('aria-labelledby',inputTitle.id); inputDialog.setAttribute('aria-describedby',inputStatus.id);
  inputStatus.setAttribute('role','status'); inputActions.className = 'dialog-commands'; inputBody.className = 'typed-input-body';
  inputDialog.append(inputTitle,inputText,inputBody,inputStatus,inputActions);

  let pickerBusy = false, pickerTicket = null, pickerReturn = null, pickerQueryBaseline = null, pickerCodeBaseline = null;
  const picker = el('section'), pickerTitle = el('h2'), pickerHelp = el('p'), pickerError = el('p');
  const pickerActions = el('div'), pickerRows = el('div'), codeLabel = el('label','Exact code'), pickerCode = el('input');
  picker.className = 'panel reference-picker'; picker.setAttribute('role','dialog'); picker.setAttribute('aria-modal','true'); picker.hidden = true;
  pickerTitle.id = `reference-title-${instance}`; picker.setAttribute('aria-labelledby',pickerTitle.id);
  pickerCode.type = 'text'; pickerCode.maxLength = 64; pickerCode.autocomplete = 'off'; pickerCode.spellcheck = false;
  pickerCode.setAttribute('aria-label','Exact code'); codeLabel.append(pickerCode);
  const queryLabel=el('label','Code or description'),pickerQuery=el('input');
  pickerQuery.type='search';pickerQuery.maxLength=128;pickerQuery.setAttribute('aria-label','Reference search');queryLabel.append(pickerQuery);
  pickerHelp.textContent = 'Choose an existing record. Enter its exact code to filter. Cancel keeps the current value.';
  pickerError.setAttribute('role','status'); pickerRows.setAttribute('aria-label','Reference matches');
  picker.append(pickerTitle,pickerHelp,codeLabel,queryLabel,pickerActions,pickerError,pickerRows);
  let selectedEntry = null; const selectedRecords = new Set();
  let queryEntry=null,queryDraft='',orderDraft='',filterDraft=null;
  const defaultRecordFilters=()=>({deletion:'all',posting:'all',dateFrom:'',dateTo:'',descending:false});
  const acceptedRecordDraft=catalog=>{queryEntry=catalog.entry;queryDraft=catalog.navigation.query;orderDraft=catalog.navigation.order;filterDraft={...(catalog.navigation.filters||defaultRecordFilters())};};
  const button = (text, parent, action) => {
    const node = el('button',text); node.type = 'button'; node.dataset.formAction = 'application-navigation';
    node.addEventListener('pointerdown',event => event.preventDefault()); node.addEventListener('click',action); parent.append(node); return node;
  };
  const pending = () => Boolean(inputBusy || client.inputs.length || dialogBusy || client.dialogs.length || pickerBusy || client.state?.choice || client.state?.posting?.some(item => ['uncertain','committed'].includes(item.state)) || client.pending || client.terminal || client.state?.uncertain || [...mounts.values()].some(entry => entry.mount?.hasPending()));
  function show(id, userNavigation = true) {
    if (userNavigation && (client.state?.choice || dialogModal())) return;
    if (userNavigation) navigation++;
    active = id;if(id!==null)businessView='documents';
    for (const [key, entry] of mounts) {
      if (!entry.panel.hidden && entry.panel.contains(document.activeElement)) {
        const node = document.activeElement; entry.focus = {node,start:node.selectionStart,end:node.selectionEnd};
      }
      entry.panel.hidden = key !== id; entry.tab.setAttribute('aria-selected',String(key === id));
    }
    const saved = mounts.get(id)?.focus;
    if (saved?.node && !saved.node.disabled) { saved.node.focus({preventScroll:true}); if (typeof saved.start === 'number') saved.node.setSelectionRange(saved.start,saved.end); }
    workarea.className = active && client.state?.catalog ? 'configuration-workarea with-form' : 'configuration-workarea';
    if (client.state) paint();
  }
  async function choose(action, ticket = client.state?.choice?.ticket) {
    const choice = client.state?.choice;
    if (!choice || choice.ticket !== ticket || pickerBusy || client.pending || client.terminal || client.state.uncertain) return;
    const entry = mounts.get(choice.session); if (!entry?.mount) return;
    if (action.action === 'filter' && (typeof action.code !== 'string' || [...action.code].length > 64 ||
        /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(action.code))) {
      status = 'Enter an exact code of at most 64 characters.'; paint(); return;
    }
    if(action.action==='search'&&(typeof action.query!=='string'||[...action.query].length>128||
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(action.query))){
      status='Enter a search of at most 128 characters.';paint();return;
    }
    // Do not route cancellation through native form validation or raw code parsing.
    pickerBusy = true; paint();
    try { await entry.mount.reference({...action,ticket}); }
    finally { pickerBusy = false; paint(); }
  }
  const filter = button('Find exact code',pickerActions,() => choose({action:'filter',code:pickerCode.value}));
  const searchChoice=button('Search references',pickerActions,()=>choose({action:'search',query:pickerQuery.value}));
  const previousChoice=button('Previous choices',pickerActions,()=>choose({action:'page',cursor:client.state?.choice?.navigation?.previous}));
  const nextChoice=button('Next choices',pickerActions,()=>choose({action:'page',cursor:client.state?.choice?.navigation?.next}));
  pickerQuery.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.isComposing){event.preventDefault();choose({action:'search',query:pickerQuery.value});}});
  const cancel = button('Cancel selection',pickerActions,() => choose({action:'cancel'}));
  pickerCode.addEventListener('keydown',event => {
    if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); choose({action:'filter',code:pickerCode.value}); }
  });
  picker.addEventListener('keydown',event => {
    if (event.key === 'Escape') { event.preventDefault(); choose({action:'cancel'}); }
    if (event.key !== 'Tab') return;
    const descendants = node => [node,...Array.from(node.children || []).flatMap(descendants)];
    const nodes = descendants(picker).filter(node => ['BUTTON','INPUT','TEXTAREA'].includes(node.tagName) && !node.disabled && !node.closest('[hidden]'));
    const index = nodes.indexOf(document.activeElement);
    if (nodes.length && (event.shiftKey && index <= 0 || !event.shiftKey && (index < 0 || index === nodes.length - 1))) {
      event.preventDefault(); nodes[event.shiftKey ? nodes.length - 1 : 0].focus();
    }
  });
  function drawPicker() {
    const choice = client.state?.choice;
    picker.hidden = !choice;
    for (const node of [toolbar,entries,technical,tabs,workarea,reportPanel]) node.inert = Boolean(choice || dialogModal());
    for (const entry of mounts.values()) entry.mount?.repaint();
    if (!choice) {
      pickerTicket = null;
      if (pickerReturn && !client.terminal) {
        const owner = mounts.get(pickerReturn.session);
        if (!owner || owner.panel.hidden || owner.mount?.view.focusReference(pickerReturn)) pickerReturn = null;
      }
      return;
    }
    const newTicket = pickerTicket !== choice.ticket;
    if (newTicket) { pickerTicket = choice.ticket; pickerReturn = choice; }
    if(newTicket||pickerCodeBaseline!==choice.code){pickerCode.value=choice.code;pickerCodeBaseline=choice.code;}
    pickerTitle.textContent = 'Choose ' + choice.title;
    const disabled = pickerBusy || client.pending > 0 || client.terminal || client.state.uncertain;
    filter.disabled = cancel.disabled = pickerCode.disabled = disabled;
    const paged=Object.hasOwn(choice,'navigation'),nav=choice.navigation;
    for(const node of [queryLabel,searchChoice,previousChoice,nextChoice])node.hidden=!paged;
    pickerQuery.disabled=searchChoice.disabled=disabled;
    previousChoice.disabled=disabled||!nav?.previous;nextChoice.disabled=disabled||!nav?.next;
    if(newTicket||pickerQueryBaseline!==(nav?.query??'')){pickerQuery.value=nav?.query??'';pickerQueryBaseline=nav?.query??'';}
    pickerHelp.textContent=paged?'Search code or description in a bounded snapshot, or read fresh exact-code matches. Selection rechecks the saved record. Cancel keeps the current value.':'Choose an existing record. Enter its exact code to filter. Cancel keeps the current value.';
    pickerError.textContent = client.terminal ? 'The outcome may be unknown. Selection is locked; no request will be repeated.'
      : choice.error === 'snapshot_limit' ? 'The complete result exceeds the supported snapshot budget. No partial rows are shown. Enter an exact code to narrow the read.'
      : choice.error === 'too_many_matches' ? 'Too many matches. Enter an exact code to continue.'
      : status || (nav ? `Page ${nav.page} of ${nav.pages}; ${nav.total} matching records` : choice.rows.length ? `${choice.rows.length} matching records` : 'No matching records.');
    pickerRows.replaceChildren();
    for (const row of choice.rows) {
      const entry = el('div'), description = el('span',row.code + ' · ' + row.description);
      entry.append(description);
      const select = button('Choose record',entry,() => choose({action:'apply',choice:row.choice},choice.ticket));
      select.setAttribute('aria-label','Choose ' + row.code + ' ' + row.description); select.disabled = disabled;
      pickerRows.append(entry);
    }
    if (newTicket || !disabled && picker.contains(document.activeElement) && document.activeElement.disabled) pickerCode.focus({preventScroll:true});
    if (!disabled && document.activeElement === document.body) pickerCode.focus({preventScroll:true});
  }
  async function answerDialog(owner, ticket, answer) {
    if (dialogBusy || client.pending || client.terminal || client.state?.uncertain ||
        !client.dialogs.some(value => value.owner === owner && value.ticket === ticket && value.choices.includes(answer))) return;
    dialogBusy = true; paint();
    try { await perform('application.answerDialog',{session:owner,ticket,answer}); }
    finally { dialogBusy = false; paint(); }
  }
  dialog.addEventListener('keydown',event => {
    // There is no implicit timeout/default/Escape outcome in this profile.
    if (event.key === 'Escape') { event.preventDefault(); return; }
    if (event.key !== 'Tab') return;
    const nodes = Array.from(dialogActions.children).filter(node => !node.disabled);
    const index = nodes.indexOf(document.activeElement);
    if (nodes.length && (event.shiftKey && index <= 0 || !event.shiftKey && (index < 0 || index === nodes.length - 1))) {
      event.preventDefault(); nodes[event.shiftKey ? nodes.length - 1 : 0].focus();
    }
  });
  function drawDialog() {
    const value = client.dialogs[0]; dialog.hidden = !value;
    dialog.setAttribute('aria-modal',String(Boolean(value && !client.terminal)));
    dialog.dataset.locked = String(client.terminal);
    if (!value) {
      dialogTicket = null;
      if (dialogReturn && !client.terminal) {
        if (document.body.contains(dialogReturn) && !dialogReturn.disabled) dialogReturn.focus({preventScroll:true});
        dialogReturn = null;
      }
      return;
    }
    const fresh = dialogTicket !== value.ticket;
    if (fresh) { dialogTicket = value.ticket; dialogReturn = document.activeElement; }
    dialogTitle.textContent = value.title || (value.kind === 'question' ? 'Question' : 'Message');
    dialogText.textContent = value.text;
    dialogStatus.textContent = client.terminal ? 'The outcome may be unknown. No answer will be repeated. Retained form text can be copied.'
      : dialogBusy || client.pending ? 'Sending answer…' : 'Choose a button to continue. The owner form is paused.';
    const prior = document.activeElement?.dataset?.dialogAnswer;
    dialogActions.replaceChildren();
    for (const answer of value.choices) {
      const node = button(({ok:'OK',cancel:'Cancel',yes:'Yes',no:'No',dismiss:'Continue'})[answer],dialogActions,
        () => answerDialog(value.owner,value.ticket,answer));
      node.dataset.dialogAnswer = answer;
      node.disabled = Boolean(dialogBusy || client.pending || client.terminal || client.state.uncertain);
    }
    const target = [...dialogActions.children].find(node => node.dataset.dialogAnswer === prior) || dialogActions.children[0];
    if (!target?.disabled && (fresh || dialog.contains(document.activeElement) || document.activeElement === document.body)) target.focus({preventScroll:true});
  }
  async function answerInput(owner, ticket, action) {
    if (inputBusy || client.pending || client.terminal || client.state?.uncertain ||
        !client.inputs.some(value => value.owner === owner && value.ticket === ticket)) return;
    inputBusy = true; inputError = ''; paint();
    try {
      const result = await client.request('application.answerInput',{session:owner,ticket,...action});
      if (result.error) inputError = result.error === 'input_refused' ? 'This answer was refused. Review the value before confirming.'
        : result.error === 'input_stale' ? 'The source list changed. Nothing was selected.' : 'The completion did not finish normally. Review the owner form.';
    } catch (error) {
      inputError = error?.preDispatch ? 'Enter a supported value within the field limits.' : 'The answer outcome may be unknown. No action will be repeated.';
    } finally { inputBusy = false; paint(); }
  }
  function confirmInput(owner, ticket) {
    const value = client.inputs.find(item => item.owner === owner && item.ticket === ticket);
    if (!value || ticket !== inputTicket || inputBusy || client.pending || client.terminal) return;
    let action;
    try {
      action = value.kind === 'choice' ? {action:'choose',choice:inputSelected} : {
        action:'accept',value:value.value.type === 'String' && inputControl.value === inputInitialText ? {...value.value} : typedInput(inputField(value),value.value.type === 'Boolean' ? inputControl.checked : inputControl.value)};
      if (!validInputAnswer({session:owner,ticket,...action},client.inputs)) throw Error('Invalid input');
    } catch { inputError = 'Enter a supported value within the field limits.'; paint(); return; }
    return answerInput(owner,ticket,action);
  }
  inputDialog.addEventListener('keydown',event => {
    const value = client.inputs[0]; if (!value || inputDialog.hidden) return;
    if (event.key === 'Escape') { event.preventDefault(); answerInput(value.owner,value.ticket,{action:'cancel'}); return; }
    if (event.key === 'Enter' && !event.isComposing && !event.shiftKey && event.target === inputControl && (inputControl.tagName !== 'TEXTAREA' || event.ctrlKey || event.metaKey)) {
      event.preventDefault(); confirmInput(value.owner,value.ticket); return;
    }
    if (event.key !== 'Tab' || client.terminal) return;
    const descendants = node => [node,...Array.from(node.children || []).flatMap(descendants)];
    const nodes = descendants(inputDialog).filter(node => ['BUTTON','INPUT','TEXTAREA'].includes(node.tagName) && !node.disabled && !node.closest('[hidden]'));
    const index = nodes.indexOf(document.activeElement);
    if (nodes.length && (event.shiftKey && index <= 0 || !event.shiftKey && (index < 0 || index === nodes.length - 1))) {
      event.preventDefault(); nodes[event.shiftKey ? nodes.length - 1 : 0].focus();
    }
  });
  function drawInput() {
    const value = client.inputs[0]; inputDialog.hidden = !value || client.dialogs.length > 0;
    inputDialog.setAttribute('aria-modal',String(Boolean(value && !client.terminal && !inputDialog.hidden)));
    inputDialog.dataset.locked = String(client.terminal);
    if (!value) {
      inputTicket = null; inputControl = null; inputRows = []; inputNeedsFocus = false; inputBody.replaceChildren(); inputActions.replaceChildren();
      if (inputReturn && !client.terminal) {
        if (document.body.contains(inputReturn) && !inputReturn.disabled) inputReturn.focus({preventScroll:true});
        inputReturn = null;
      }
      return;
    }
    const fresh = inputTicket !== value.ticket;
    if (fresh) {
      inputTicket = value.ticket; inputReturn = document.activeElement; inputError = ''; inputNeedsFocus = true; inputSelected = value.initial;
      inputBody.replaceChildren(); inputActions.replaceChildren(); inputControl = null; inputRows = [];
      if (value.kind === 'input') {
        const label = el('label','Value'); inputControl = el(value.value.type === 'String' ? 'textarea' : 'input'); inputControl.dataset.valueInput = 'scalar';
        inputControl.setAttribute('aria-label',value.text || 'Value'); inputControl.autocomplete = 'off';
        if (value.value.type === 'Boolean') { inputControl.type = 'checkbox'; inputControl.checked = value.value.value; }
        else { if (value.value.type !== 'String') inputControl.type = 'text'; else inputControl.rows = 3; inputControl.value = scalarText(value.value,value.editor);
          inputControl.spellcheck = false; if (value.value.type === 'Number') inputControl.inputMode = 'decimal'; }
        inputInitialText = inputControl.value;
        const hint = el('p',value.value.type === 'String' ? 'Enter keeps a line break. Ctrl+Enter confirms. Unchanged text preserves its original line endings.' : inputHint(inputField(value))); inputControl.setAttribute('aria-describedby',inputStatus.id);
        inputControl.addEventListener('input',() => { inputError = ''; inputStatus.textContent = hint.textContent; });
        label.append(inputControl); inputBody.append(label,hint);
      } else {
        const group = el('div'); group.setAttribute('role','radiogroup'); group.setAttribute('aria-label',value.title || 'Choose a value');
        for (const row of value.choices) {
          const label = el('label'), radio = el('input'); radio.type = 'radio'; radio.name = `input-choice-${instance}`;
          radio.dataset.valueChoice = row.choice; radio.checked = inputSelected === row.choice;
          radio.setAttribute('aria-label',row.presentation || scalarText(row.value));
          radio.addEventListener('change',() => {
            if (client.terminal || inputBusy || client.pending || inputTicket !== value.ticket || !client.inputs.some(i => i.ticket === value.ticket)) return;
            inputSelected = row.choice; inputError = ''; paint();
          });
          label.append(radio,el('span',row.presentation || scalarText(row.value))); group.append(label); inputRows.push(radio);
        }
        if (!value.choices.length) group.append(el('p','No choices are available. Cancel to continue.'));
        inputBody.append(group);
      }
      const accept = button('OK',inputActions,() => confirmInput(value.owner,value.ticket)); accept.dataset.inputAction = 'accept';
      const cancelInput = button('Cancel',inputActions,() => answerInput(value.owner,value.ticket,{action:'cancel'})); cancelInput.dataset.inputAction = 'cancel';
    }
    const disabled = Boolean(inputBusy || client.pending || client.terminal || client.state.uncertain);
    inputTitle.textContent = value.title || (value.kind === 'input' ? 'Enter a value' : 'Choose a value');
    inputText.textContent = value.kind === 'input' ? value.text : 'Choose one item and confirm. Cancel returns no value.';
    inputStatus.textContent = client.terminal ? 'The outcome may be unknown. Retained input is copy-only; no answer will be repeated.'
      : inputBusy || client.pending ? 'Sending answer…' : inputError || 'The owner form is paused. Cancel does not submit the input.';
    if (inputControl) { inputControl.readOnly = disabled; inputControl.disabled = value.value.type === 'Boolean' && disabled; }
    for (const radio of inputRows) { radio.checked = radio.dataset.valueChoice === inputSelected; radio.disabled = disabled; }
    for (const node of inputActions.children) node.disabled = disabled || node.dataset.inputAction === 'accept' && value.kind === 'choice' && inputSelected === null;
    if (inputNeedsFocus && !disabled && !inputDialog.hidden) {
      const target = inputControl || inputRows.find(row => row.checked) || inputRows[0] || inputActions.children[1];
      target.focus({preventScroll:true});
      if (document.activeElement === target) inputNeedsFocus = false;
    }
  }
  function reconcileSelection() {
    const catalog = client.state?.catalog;
    if (!catalog || selectedEntry !== catalog.entry) selectedRecords.clear();
    selectedEntry = catalog?.entry ?? null;
    const keys = new Set(catalog?.rows.map(row => row.key) || []);
    for (const key of selectedRecords) if (!keys.has(key)) selectedRecords.delete(key);
  }
  function drawCatalog() {
    reconcileSelection(); catalogPanel.replaceChildren();
    const catalog = client.state?.catalog;
    catalogPanel.hidden = !catalog;
    workarea.className = active && catalog ? 'configuration-workarea with-form' : 'configuration-workarea';
    if (!catalog) return;
    const entry = client.state.entries.find(entry => entry.id === catalog.entry);
    const posting = entry.kind === 'posting-document', document = posting || entry.kind === 'document-object';
    const heading = el('h2',entry.title), actions = el('div'); actions.className = 'catalog-commands';
    const unavailable = () => Boolean(client.state?.choice || dialogModal()) || client.terminal || client.state?.uncertain || client.state?.kind === 'closed' || client.pending > 0;
    const create = button(document ? 'New document' : 'New record',actions,() => { if (!unavailable()) openForm(catalog.entry); });
    const openSelected = () => {
      // Resolve from the live set and latest projection, never a captured row
      // index or a previous render's single selection.
      reconcileSelection();
      const current = client.state?.catalog, key = [...selectedRecords][0];
      if (!unavailable() && selectedRecords.size === 1 && current?.rows.some(row => row.key === key)) openForm(current.entry,key);
    };
    const open = button('Open selected',actions,openSelected);
    const refresh = button('Refresh records',actions,() => { if (!unavailable()) perform('application.catalog',{entry:catalog.entry}); });
    if (catalog.navigation) {
      const nav=catalog.navigation;
      if(queryEntry!==catalog.entry)acceptedRecordDraft(catalog);
      const search=el('input');search.type='search';search.value=queryDraft;search.maxLength=128;search.setAttribute('aria-label','Search records');
      search.addEventListener('input',()=>{queryDraft=search.value;});
      const order=el('select');order.setAttribute('aria-label','Record order');
      for(const key of (document?['date','number']:['code','description'])){const option=el('option',key);option.value=key;order.append(option);}
      order.value=orderDraft;order.addEventListener('change',()=>{orderDraft=order.value;});
      const apply=(reset=false)=>{
        if(unavailable())return;
        const filters=reset?defaultRecordFilters():{...filterDraft};
        const nondefault=filters.deletion!=='all'||filters.posting!=='all'||filters.dateFrom!==''||filters.dateTo!==''||filters.descending;
        perform('application.catalogFilter',{entry:catalog.entry,snapshot:nav.snapshot,query:reset?'':queryDraft,order:reset?(document?'date':'code'):orderDraft,...(nondefault?{filters}:{})});
      };
      const controls=[];
      const choice=(label,key,values)=>{
        const wrapper=el('label',label),input=el('select');input.setAttribute('aria-label',label);
        for(const value of values){const option=el('option',value);option.value=value;input.append(option);}
        input.value=filterDraft[key];input.addEventListener('change',()=>{filterDraft[key]=input.value;});wrapper.append(input);actions.append(wrapper);controls.push(input);
      };
      choice('Deletion filter','deletion',['all','unmarked','marked']);
      if(document){
        choice('Posting filter','posting',['all','posted','unposted']);
        for(const [key,label] of [['dateFrom','Date from (inclusive)'],['dateTo','Date through (inclusive)']]){
          const wrapper=el('label',label),input=el('input');input.type='date';input.value=filterDraft[key];input.setAttribute('aria-label',label);input.min='0001-01-01';input.max='9999-12-31';
          input.addEventListener('input',()=>{filterDraft[key]=input.value;});wrapper.append(input);actions.append(wrapper);controls.push(input);
        }
      }
      const descending=el('input'),descendingLabel=el('label','Descending order');descending.type='checkbox';descending.checked=filterDraft.descending;descending.setAttribute('aria-label','Descending order');
      descending.addEventListener('change',()=>{filterDraft.descending=descending.checked;});descendingLabel.append(descending);actions.append(descendingLabel);controls.push(descending);
      search.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();apply();}});
      actions.append(search,order);const filter=button('Search records',actions,()=>apply());
      const applyFilters=button('Apply filters',actions,()=>apply());
      const resetFilters=button('Reset filters',actions,()=>apply(true));
      for(const control of [...controls,applyFilters,resetFilters])control.disabled=unavailable();
      const previous=button('Previous records',actions,()=>{if(!unavailable()&&nav.previous)perform('application.catalogPage',{entry:catalog.entry,snapshot:nav.snapshot,cursor:nav.previous});});
      const next=button('Next records',actions,()=>{if(!unavailable()&&nav.next)perform('application.catalogPage',{entry:catalog.entry,snapshot:nav.snapshot,cursor:nav.next});});
      previous.disabled=unavailable()||nav.previous===null;next.disabled=unavailable()||nav.next===null;
      search.disabled=order.disabled=filter.disabled=unavailable();
      const page=el('span',`Page ${nav.page} of ${nav.pages}; ${nav.total} matching records`);page.setAttribute('aria-live','polite');actions.append(page);
    }
    const count = el('span'); count.setAttribute('aria-label','Selected record count'); count.setAttribute('aria-live','polite'); actions.append(count);
    const table = el('table'), head = el('thead'), headings = el('tr');
    for (const title of (document ? ['Select','Number','Date','Deletion mark',...(posting ? ['Posted'] : [])] : ['Select','Code','Description','Deletion mark'])) headings.append(el('th',title));
    head.append(headings);table.append(head);const body = el('tbody'); table.append(body);
    const rows = [];
    function paintSelection() {
      for (const {row,check,key} of rows) { const checked = selectedRecords.has(key); check.checked = checked; check.disabled = unavailable(); row.setAttribute('aria-selected',String(checked)); }
      count.textContent = `${selectedRecords.size} selected`;
      open.disabled = unavailable() || selectedRecords.size !== 1; create.disabled = refresh.disabled = unavailable();
    }
    function select(key, multiple) {
      if (unavailable()) return;
      if (multiple) { if (selectedRecords.has(key)) selectedRecords.delete(key); else selectedRecords.add(key); }
      else { selectedRecords.clear(); selectedRecords.add(key); }
      paintSelection();
    }
    for (const record of catalog.rows) {
      const row = el('tr'), selectCell = el('td'), check = el('input'); check.type = 'checkbox'; row.tabIndex = 0;
      row.dataset.recordKey = record.key;check.setAttribute('aria-label',`Select ${document ? record.number : record.code} ${document ? record.date : record.description}`);
      check.addEventListener('click',event => { event.stopPropagation?.(); select(record.key,true); });
      row.addEventListener('click',event => select(record.key,Boolean(event.ctrlKey || event.metaKey)));
      row.addEventListener('keydown',event => {
        if (event.target && event.target !== row) return;
        if (event.key === ' ') { event.preventDefault();select(record.key,Boolean(event.ctrlKey || event.metaKey)); }
        if (event.key === 'Enter') { event.preventDefault();if (selectedRecords.size === 1 && selectedRecords.has(record.key)) openSelected(); }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault(); const index = rows.findIndex(item => item.row === row);
          rows[index+(event.key === 'ArrowDown'?1:-1)]?.row.focus();
        }
      });
      selectCell.append(check);row.append(selectCell,el('td',document ? record.number : record.code),el('td',document ? record.date : record.description),el('td',record.deletionMark?'Marked':''));
      if (posting) row.append(el('td',record.posted ? 'Posted' : 'Not posted'));
      rows.push({row,check,key:record.key});body.append(row);
    }
    catalogPanel.append(heading,actions,el('p','Records snapshot. Refresh shows external changes; Save refreshes this list without replacing other open drafts.'),table);
    if (!catalog.rows.length) catalogPanel.append(el('p','No records yet.'));
    paintSelection();
    workarea.className = active ? 'configuration-workarea with-form' : 'configuration-workarea';
  }
  function paint() {
    browserHost?.notify();
    shell.inert = recovering;
    applicationMessages.replaceChildren(...(client.state?.messages || []).map(message => el('p',message)));
    applicationMessages.hidden = !client.state?.messages?.length;
    exitWarning.textContent = client.state?.exitWarning || ''; exitWarning.hidden = !exitWarning.textContent;
    title.textContent = demoRecovery?'Документы и регистры':client.state?.title || 'Configuration forms';
    notice.textContent = client.terminal ? 'Connection lost. All forms are locked; copy pending edits before leaving. Requests will not be replayed.' : status;
    const disabled = client.terminal || !client.state || client.state.kind === 'closed' || Boolean(client.state.choice || dialogModal());
    close.disabled = disabled; entries.replaceChildren();technicalEntries.replaceChildren();
    for (const entry of client.state?.entries || []) {
      if (entry.kind === 'owned-form') continue;
      const business=['catalog-object','document-object','posting-document'].includes(entry.kind);
      const node = button(entry.title || `Form ${entry.id}`,demoRecovery&&!business?technicalEntries:entries,() => {
        businessView='documents';
        if (['catalog-object','document-object','posting-document'].includes(entry.kind)) { show(null);perform('application.catalog',{entry:entry.id}); }
        else openForm(entry.id);
      });
      node.disabled = disabled || !['catalog-object','document-object','posting-document'].includes(entry.kind) && client.state.sessions.length >= 8;
    }
    if(demoRecovery && client.state?.reports?.length){
      const register=button('Остатки товаров',entries,()=>{if(disabled||pending())return;businessView='register';show(null);});
      register.setAttribute('aria-label','Регистр накопления Остатки товаров');register.setAttribute('aria-pressed',String(businessView==='register'));register.disabled=disabled||pending();
    }
    for (const [id,entry] of mounts) {
      const blocked = Boolean(client.state?.sessions.find(value => value.id === id)?.blocked);
      entry.ownerNotice.hidden = !blocked;
      entry.ownerNotice.textContent = client.inputs.some(value => value.owner === id) ? 'This form is paused for an input answer. Pending text is retained.' : client.dialogs.some(value => value.owner === id) ? 'This form is paused for a dialog answer. Pending text is retained.' : blocked ? 'This form is paused while its owned form is open. Pending text is retained; finish or close the owned form to continue.' : '';
      if (client.terminal && !recovering) entry.mount?.lock();
      else entry.mount?.repaint();
    }
    postingPanel.replaceChildren();
    const posting = client.state?.posting?.find(item => item.session === active);
    postingPanel.hidden = !posting;
    if (posting) {
      const text = posting.state === 'uncertain' ? 'Write outcome unknown. Close this draft and reopen the current record from the list. Reopening does not confirm the previous write' :
        posting.state === 'committed' ? 'Write completed. Refresh the current record to see its saved values' :
        posting.posted ? 'Posted' : 'Not posted';
      postingPanel.append(el('p',`Posting operation: ${posting.state}${posting.error ? ' ('+posting.error+')' : ''}. ${text}.`));
      if (['uncertain','committed'].includes(posting.state)) {
        const refresh = posting.state === 'committed';
        const action = button(refresh ? 'Refresh saved record' : 'Discard draft',postingPanel,async () => {
          if (client.pending || client.terminal || client.state.uncertain) return;
          const owner = posting.session;
          const result = await perform(refresh ? 'application.refreshPosting' : 'application.discardPosting',{session:owner});
          if (refresh && result && mounts.has(owner)) await mounts.get(owner).mount.refresh();
        });
        action.disabled = client.pending > 0 || client.terminal || client.state.uncertain;
      }
    }
    drawCatalog(); drawPicker(); drawDialog(); drawInput(); reportView.update(client.state);
    if(demoRecovery){reportPanel.hidden=businessView!=='register';workarea.hidden=businessView==='register';postingPanel.hidden=businessView==='register'||!posting;}
  }
  function reconcile(result, request) {
    if(!result.error&&['application.catalogFilter','application.catalog'].includes(request?.method)&&client.state?.catalog?.entry===request.params.entry&&client.state.catalog.navigation)acceptedRecordDraft(client.state.catalog);
    status = result.error === 'form_capacity'
      ? 'This saved document does not fit the editor data limit. Nothing was opened or changed. Other forms and reports remain available.'
      : result.error ? `Application: ${result.error}` : '';
    const fresh = []; let removedActive = false;
    for (const [id, entry] of mounts) if (!client.state.sessions.some(session => session.id === id)) {
      entry.panel.remove(); entry.tab.remove(); mounts.delete(id); if (active === id) { active = null; removedActive = true; }
    }
    for (const session of client.state.sessions) {
      if (mounts.has(session.id)) { mounts.get(session.id).tab.textContent = session.title; continue; }
      const id = session.id, panel = el('section'); panel.hidden = true; panels.append(panel);
      const tab = button(session.title || 'Form',tabs,() => show(id));
      const ownerNotice = el('p'); ownerNotice.hidden = true; ownerNotice.setAttribute('role','status');
      const entry = {panel,tab,ownerNotice,mount:null,focus:null}; mounts.set(id,entry); fresh.push(id);
      entry.mount = mountForm(environment,panel,{transport: request => client.form(id,request,recovering),isActive: () => active === id,
        businessBlocked: () => recovering || Boolean(client.state?.sessions.find(value => value.id === id)?.blocked),
        referenceActive: () => Boolean(client.state?.choice || dialogModal()),
        onReference: Object.hasOwn(client.state,'choice') ? ({revision,action}) => client.reference(id,revision,action) : null,
        onChange: () => { if (entry.mount?.client?.transportFailed) client.lock(); paint(); }});
      // mountForm creates its own root content. Attach the owner notice after
      // that initial replacement, otherwise the retained node is detached.
      panel.insertBefore(ownerNotice, panel.children[0] || null);
    }
    try {
      if (['application.answerDialog','application.answerInput'].includes(request?.method) && result.form) {
        const target = mounts.get(result.session);
        if (!target?.mount) throw Error('Retired dialog owner');
        target.mount.adoptExternal(result.form);
      }
      for (const update of result.updates || []) {
        const target = mounts.get(update.session);
        if (!target?.mount) throw Error('Retired completion owner');
        target.mount.adoptExternal(update.form);
      }
    } catch {
      // A malformed/stale or concurrently busy owner cannot safely adopt an
      // already executed completion. Lock the family; never replay the result.
      client.lock(); status = 'Completion state could not be reconciled. All forms are locked.';
    }
    const generation = ['application.open','application.openRecord','application.openRecorder'].includes(request?.method) ? intents.get(request.params.request) : undefined;
    if (fresh.length && (generation === undefined || generation === navigation)) show(client.state.active || fresh.at(-1),false);
    else if (result.session && generation === navigation && mounts.has(result.session)) show(result.session,false);
    else if (removedActive) show(client.state.active,false);
    paint();
  }
  async function perform(method,params) {
    try { return await client.request(method,params); }
    catch(error) {
      if(error?.preDispatch && method.startsWith('application.report'))return {error:'report_unavailable'};
      status = error?.preDispatch&&method==='application.catalogFilter'?'Record filters are invalid. Check the dates and selected values.':'Application connection failed.'; paint();
    }
    finally { paint(); }
  }
  function openForm(entry, record = null) {
    if (client.state?.choice || dialogModal()) return Promise.resolve();
    const key = `${entry}:${record ?? ''}`;
    if (openings.has(key)) return openings.get(key);
    const token = `open-${instance}-${++openToken}`; intents.set(token,navigation);
    const params = {entry,request:token}; if (record !== null) params.record = record;
    const opening = perform(record === null?'application.open':'application.openRecord',params).finally(() => { openings.delete(key); intents.delete(token);paint(); });
    openings.set(key,opening); return opening;
  }
  function openRecorder(recorder) {
    if(pending())return Promise.resolve();
    const key='recorder:'+recorder;if(openings.has(key))return openings.get(key);
    const token=`open-${instance}-${++openToken}`;intents.set(token,navigation);
    const opening=perform('application.openRecorder',{recorder,request:token}).finally(()=>{openings.delete(key);intents.delete(token);paint();});
    openings.set(key,opening);return opening;
  }
  const close = button('Close application',toolbar,async () => {
    if (pending() || mounts.size) { status = 'Close each form, including hidden tabs, before closing the application.'; paint(); return; }
    await perform('application.close',{});
  });
  workarea.append(catalogPanel,panels);shell.append(title,toolbar,applicationMessages,exitWarning,entries,technical,tabs,notice,postingPanel,workarea,reportPanel,picker,dialog,inputDialog); root.replaceChildren(shell);
  if (!exchange) exchange = browserHost.transport;
  const surfaceExchange = exchange;
  exchange = request => { if (destroyed) throw Error('Application mount destroyed'); return surfaceExchange(request); };
  client = new ApplicationClient(exchange,reconcile,() => { for (const entry of mounts.values()) entry.mount?.lock(); paint(); });
  const warnBeforeUnload = event => { if (pending()) { event.preventDefault(); event.returnValue = ''; } };
  environment.addEventListener('beforeunload',warnBeforeUnload);
  browserHost?.setPending(pending, () => Boolean(client.terminal || client.state?.uncertain));
  browserHost?.setInspectionAllowed(() => Boolean((client.terminal || client.state?.uncertain) && !client.pending &&
    !pickerBusy && !client.state?.choice && mounts.size &&
    [...mounts.values()].every(entry => entry.mount?.client?.locked && !entry.mount.client.busy) &&
    ([...mounts.values()].some(entry => entry.mount?.client?.snapshot?.items.some(item => item.kind === 'group')) ||
      client.state.sessions.some(session => Object.hasOwn(session,'owner')))));
  const resume = async () => {
    if (destroyed) throw Error('Application mount destroyed');
    try {
      if (client.semanticUnknown || client.terminal&&!demoRecovery) throw Error('Unknown semantic outcome');
      recovering=demoRecovery;
      paint();
      const retained = new Set(mounts.keys());
      const result = await (demoRecovery?client.recoveryRead('application.hello',{protocol:APPLICATION_PROTOCOL,dialogCapability:DIALOG_CAPABILITY,inputCapability:INPUT_CAPABILITY}):client.request('application.hello',{protocol:APPLICATION_PROTOCOL,dialogCapability:DIALOG_CAPABILITY,inputCapability:INPUT_CAPABILITY}));
    for (const [id,entry] of mounts) {
        if (retained.has(id)) await (demoRecovery?entry.mount.recoverReadOnly():entry.mount.reconcileOwnership()); else await entry.mount.ready;
        if (entry.mount.client?.transportFailed || entry.mount.client?.outcomeUnknown) throw Error('Unknown form outcome');
      }
      if(demoRecovery)client.finishReadRecovery();
      return result;
    } finally {
      recovering=false;
      // Reconciliation paints while the hello request is still pending.
      // Recompute controls after it settles; ownership and error gates remain.
      paint();
    }
  };
  paint(); const ready = browserHost ? browserHost.start(resume) : perform('application.hello',{protocol:APPLICATION_PROTOCOL,dialogCapability:DIALOG_CAPABILITY,inputCapability:INPUT_CAPABILITY});
  const canLeave = () => !destroyed && Boolean(client.state) && !pending() && !mounts.size && !openings.size;
  const destroy = () => {
    if (destroyed) return;
    if (!canLeave()) throw Error('Finish current application surface');
    destroyed = true;
    environment.removeEventListener('beforeunload',warnBeforeUnload);
    browserHost?.attachment?.dispose();
    root.replaceChildren();
  };
  return {ready,client,mounts,show,pending,openForm,browserHost,canLeave,destroy,resume,recoveryReady:()=>!client.pending&&!client.terminal&&!client.state?.uncertain&&!client.state?.posting?.some(p=>['uncertain','committed'].includes(p.state))&&[...mounts.values()].every(e=>!e.mount.client?.busy&&!e.mount.client?.transportFailed&&!e.mount.client?.outcomeUnknown)};
}
if (typeof window !== 'undefined' && window.document?.getElementById('configuration-app')) mountApplication(window,window.document.getElementById('configuration-app'));

return {mountApplication};
})();
