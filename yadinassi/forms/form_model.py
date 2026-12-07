"""Bounded programmatic managed-form model; rendering is deliberately external.

Native semantics are provisional until the managed-form oracle is acquired.
!todo Nested/dynamic form data schemas, standard persistence commands and layout
are not part of this bounded host slice. No network, file or database write capability.
"""
from decimal import Decimal
from enum import Enum
from yadinassi.types.values import BSLObject, BSLArray, BSLType, NULL
from yadinassi.temporal.dates import BSLDate
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.streams.file_io import _FileMethods, _methods

MAX_ATTRIBUTES = 128
MAX_ITEMS = 128
MAX_COMMANDS = 64
MAX_TEXT = 65536
MAX_NAME = 128
MAX_TOTAL_TEXT = 262144
MAX_ALLOCATED = 1024


def text(value, limit=MAX_TEXT):
    if type(value) is not str or len(value) > limit or '\x00' in value:
        raise ValueError('Форма: недопустимая строка или превышен предел')
    return value


def name(value):
    value = text(value, MAX_NAME)
    if not value or not value.isidentifier():
        raise ValueError('Форма: недопустимое имя')
    return value


def scalar(value):
    if value is None or value is NULL or type(value) in (bool, BSLDate):
        return value
    if type(value) is str:
        return text(value)
    if type(value) is Decimal:
        if not value.is_finite() or value.__sizeof__() > 2048:
            raise ValueError('Форма: превышен предел числа')
        parts = value.as_tuple()
        if len(parts.digits) > 128 or abs(parts.exponent) > 4096:
            raise ValueError('Форма: превышен предел числа')
        return value
    # !todo Scoped CatalogRef transport needs native form-context measurements.
    raise TypeError('Форма: поддерживаются только скалярные данные')


from .form_references import is_reference, adjust as adjust_form_value, require_scope


class BSLFormAttribute(BSLObject):
    def __init__(self, attribute_name, value_type, path='', title='', saved_data=False, *, _form_session=None):
        if _form_session is not None:
            _form_session.form._check(True)
        self._session = _form_session
        self.name = name(attribute_name)
        if not is_reference(value_type):
            if type(value_type) is not BSLTypeDescription:
                raise TypeError('РеквизитФормы: требуется ОписаниеТипов')
            allowed = (BSLType.STRING, BSLType.NUMBER, BSLType.BOOLEAN, BSLType.DATE)
            if len(value_type.types) != 1 or value_type.types[0] not in allowed:
                raise ValueError('РеквизитФормы: пока поддерживается один скалярный тип')
            if (value_type.string_qualifiers.length > MAX_TEXT or
                    value_type.number_qualifiers.digits > 128 or value_type.number_qualifiers.fraction_digits > 128):
                raise ValueError('РеквизитФормы: превышен предел квалификаторов')
        if text(path, MAX_NAME):
            raise ValueError('РеквизитФормы: вложенные реквизиты пока не поддерживаются')
        if type(saved_data) is not bool:
            raise TypeError('РеквизитФормы: ожидается Булево')
        if saved_data:
            raise ValueError('РеквизитФормы: сохраняемые данные/стандартная запись пока не поддерживаются')
        self.value_type, self.title, self.saved_data = value_type, text(title, 1024), saved_data

    def _copy(self, session=None):
        result = BSLFormAttribute(self.name,self.value_type,'',self.title,self.saved_data)
        result._session = session
        return result
    def _check(self):
        if self._session is not None: self._session.form._check(True)
    def set_member(self, member, value):
        self._check()
        values = [self.name,self.value_type,'',self.title,self.saved_data]
        indexes = {'name':0,'имя':0,'type':1,'тип':1,'path':2,'путь':2,
                   'title':3,'заголовок':3,'storeddata':4,'сохраняемыеданные':4}
        if member.casefold() not in indexes: return super().set_member(member,value)
        values[indexes[member.casefold()]] = value
        candidate = BSLFormAttribute(*values)
        self.name,self.value_type,self.title,self.saved_data = candidate.name,candidate.value_type,candidate.title,candidate.saved_data
    def get_member(self, member):
        self._check()
        fields = {'имя': self.name, 'name': self.name, 'тип': self.value_type,
                  'type': self.value_type, 'путь': '', 'path': '', 'заголовок': self.title,
                  'title': self.title, 'сохраняемыеданные': self.saved_data,
                  'storeddata': self.saved_data}
        if member.casefold() in fields: return fields[member.casefold()]
        return super().get_member(member)


class BSLFormFieldView(Enum):
    INPUT = ('InputField', 'ПолеВвода')
    CHECKBOX = ('CheckBoxField', 'ПолеФлажка')
    LABEL = ('LabelField', 'ПолеНадписи')


class _FieldViews(BSLObject):
    def get_member(self, member):
        for view in BSLFormFieldView:
            if member.casefold() in [v.casefold() for v in view.value]: return view
        return super().get_member(member)


FORM_FIELD_VIEWS = _FieldViews()


class _Owned(_FileMethods):
    def __init__(self, form): self._form, self._removed = form, False
    def _check(self, server=False):
        self._form._check(server)
        if self._removed: raise ValueError('Форма: объект удален')


class BSLFormCommand(_Owned):
    def __init__(self, form, command_name):
        super().__init__(form)
        self.name, self.title, self.action = command_name, '', ''
    def get_member(self, member):
        self._check()
        fields = {'name': self.name, 'имя': self.name, 'title': self.title,
                  'заголовок': self.title, 'action': self.action, 'действие': self.action}
        if member.casefold() in fields: return fields[member.casefold()]
        return super().get_member(member)
    def set_member(self, member, value):
        self._check(True)
        key = member.casefold()
        if key in ('action', 'действие'):
            self._form._bind(value, 'client', 1)
            self.action = value
        elif key in ('title', 'заголовок'): self.title = text(value, 1024)
        else: return super().set_member(member, value)


class BSLFormField(_Owned):
    _methods = _methods(('set_action', False, 'SetAction УстановитьДействие'), ('get_action', True, 'GetAction ПолучитьДействие'))
    def __init__(self, form, item_name):
        super().__init__(form)
        self.name, self.title, self.data_path = item_name, '', ''
        self.visible, self.enabled, self.read_only = True, True, False
        self.view = BSLFormFieldView.INPUT
        self.action = ''
    def set_action(self, event_name, handler):
        self._check(True)
        if text(event_name, MAX_NAME).casefold() not in ('onchange', 'приизменении'):
            raise ValueError('ПолеФормы: событие пока не поддерживается')
        # !todo Native handler Element argument convention is an acquisition gate.
        self._form._bind(handler, 'client', 1)
        self.action = handler
    @property
    def _bsl_proc_setaction(self):
        if type(self) not in (BSLFormField, BSLFormTable):
            raise ValueError('Метод объекта не обнаружен: SetAction')
        from yadinassi.execution.direct.python_direct_form_objects import bind_model_method
        return bind_model_method(self, BSLFormField.set_action)

    def get_action(self, event_name):
        self._check(True)
        if text(event_name, MAX_NAME).casefold() not in ('onchange', 'приизменении'):
            raise ValueError('ПолеФормы: событие пока не поддерживается')
        return self.action
    @property
    def _bsl_value_getaction(self):
        if type(self) not in (BSLFormField, BSLFormTable):
            raise ValueError('Метод объекта не обнаружен: GetAction')
        from yadinassi.execution.direct.python_direct_form_objects import bind_model_method
        return bind_model_method(self, BSLFormField.get_action)

    _bsl_proc_getaction = _bsl_value_getaction

    def get_member(self, member):
        self._check()
        key = member.casefold()
        if key in ('datapath', 'путькданным'):
            self._check(True)
            return self.data_path
        fields = {'name': self.name, 'имя': self.name, 'title': self.title,
                  'заголовок': self.title, 'visible': self.visible, 'видимость': self.visible,
                  'enabled': self.enabled, 'доступность': self.enabled,
                  'readonly': self.read_only, 'толькопросмотр': self.read_only,
                  'type': self.view, 'вид': self.view}
        if key in fields: return fields[key]
        return super().get_member(member)
    def set_member(self, member, value):
        self._check()
        key = member.casefold()
        if key in ('datapath', 'путькданным'):
            self._check(True)
            if self.data_path: raise ValueError('ПолеФормы: ПутьКДанным уже задан')
            value = name(value)
            if value.casefold() not in self._form._attributes: raise ValueError('ПолеФормы: реквизит не найден')
            self.data_path = value
        elif key in ('title', 'заголовок'): self.title = text(value, 1024)
        elif key in ('visible', 'видимость', 'enabled', 'доступность', 'readonly', 'толькопросмотр'):
            if type(value) is not bool: raise TypeError('ПолеФормы: ожидается Булево')
            attr = {'visible':'visible','видимость':'visible','enabled':'enabled','доступность':'enabled','readonly':'read_only','толькопросмотр':'read_only'}[key]
            setattr(self, attr, value)
        elif key in ('type', 'вид'):
            if type(value) is not BSLFormFieldView: raise TypeError('ПолеФормы: ожидается ВидПоляФормы')
            if self.data_path: raise ValueError('ПолеФормы: изменение вида связанного поля пока не поддерживается')
            self.view = value
        else: return super().set_member(member, value)


class BSLFormTable(BSLFormField):
    """One fixed-schema table view with control-local current-row selection."""
    def __init__(self, form, item_name):
        super().__init__(form, item_name)
        self.current_row = None

    def _table(self):
        table = self._form._tables.get(self.data_path.casefold())
        if table is None: raise ValueError('ТаблицаФормы: таблица не привязана')
        return table

    def get_member(self, member):
        self._check(); key = member.casefold()
        if key in ('currentrow', 'текущаястрока'):
            if self.current_row is None: return None
            self._table()._lookup_id(self.current_row)
            return Decimal(self.current_row)
        if key in ('currentdata', 'текущиеданные'):
            return None if self.current_row is None else self._table()._lookup_id(self.current_row)
        if key in ('type', 'вид'):
            raise ValueError('ТаблицаФормы: свойство не поддерживается')
        return super().get_member(member)

    def set_member(self, member, value):
        self._check(); key = member.casefold()
        if key in ('datapath', 'путькданным'):
            self._check(True)
            if self.data_path: raise ValueError('ТаблицаФормы: ПутьКДанным уже задан')
            value = name(value)
            if value.casefold() not in self._form._tables: raise ValueError('ТаблицаФормы: таблица не найдена')
            if any(type(item) is BSLFormTable and item is not self and item.data_path.casefold() == value.casefold()
                   for item in self._form.items._values.values()):
                raise ValueError('ТаблицаФормы: таблица уже привязана')
            self.data_path = value
        elif key in ('currentrow', 'текущаястрока'):
            if value is None:
                self.current_row = None; return
            if (type(value) is not Decimal or not value.is_finite() or
                    value != value.to_integral_value() or not 1 <= value <= 4096):
                raise ValueError('ТаблицаФормы: неверный идентификатор строки')
            self._table()._lookup_id(int(value))
            self.current_row = int(value)
        elif key in ('currentdata', 'текущиеданные', 'type', 'вид'):
            raise ValueError('ТаблицаФормы: свойство недоступно для изменения')
        else: return super().set_member(member, value)


class BSLFormGroup(BSLFormField):
    """Configuration-owned container with appearance only, no data or events."""
    _methods = {}
    def get_member(self, member):
        if member.casefold() not in ('name', 'имя', 'title', 'заголовок', 'visible',
                'видимость', 'enabled', 'доступность', 'readonly', 'толькопросмотр'):
            self._check()
            raise ValueError('ГруппаФормы: свойство не поддерживается')
        return super().get_member(member)
    def set_member(self, member, value):
        if member.casefold() not in ('title', 'заголовок', 'visible', 'видимость',
                'enabled', 'доступность', 'readonly', 'толькопросмотр'):
            self._check()
            raise ValueError('ГруппаФормы: структура доступна только конфигурации')
        return super().set_member(member, value)


class BSLFormButton(BSLFormField):
    _methods = {}
    def __init__(self, form, item_name):
        super().__init__(form, item_name)
        self.command_name = ''
    def get_member(self, member):
        if member.casefold() in ('commandname', 'имякоманды'):
            self._check(); return self.command_name
        return super().get_member(member)
    def set_member(self, member, value):
        if member.casefold() in ('commandname', 'имякоманды'):
            self._check(True); value = name(value)
            if value.casefold() not in self._form.commands._values: raise ValueError('КнопкаФормы: команда не найдена')
            self.command_name = value
        elif member.casefold() in ('datapath','путькданным','type','вид'):
            raise ValueError('КнопкаФормы: свойство не поддерживается')
        else: return super().set_member(member, value)


class BSLFormCollection(_Owned):
    _methods = _methods(('add', True, 'Add Добавить'), ('find', True, 'Find Найти'),
                        ('count', True, 'Count Количество'), ('delete', False, 'Delete Удалить'))
    def __init__(self, form, commands=False):
        super().__init__(form); self._values = {}; self._commands = commands
    def add(self, item_name, item_type=None, parent=None):
        self._check(True); item_name = name(item_name); key = item_name.casefold()
        if not self._commands and self._form._layout:
            raise ValueError('Форма: структура конфигурации неизменяема')
        limit = MAX_COMMANDS if self._commands else MAX_ITEMS
        if self._form._session._allocated >= MAX_ALLOCATED: raise ValueError("Форма: превышен предел созданных объектов")
        if key in self._values or len(self._values) >= limit: raise ValueError('Форма: повторное имя или превышен предел')
        if self._commands:
            if item_type is not None or parent is not None: raise TypeError('КомандыФормы: неверные параметры')
            item = BSLFormCommand(self._form, item_name)
        else:
            if parent is not None and parent is not self._form: raise ValueError('Форма: вложенные элементы пока не поддерживаются')
            if item_type is BSLType.FORM_FIELD: item = BSLFormField(self._form, item_name)
            elif item_type is BSLType.FORM_BUTTON: item = BSLFormButton(self._form, item_name)
            elif item_type is BSLType.FORM_TABLE:
                from .form_tables import MAX_TABLES
                if sum(type(x) is BSLFormTable for x in self._values.values()) >= MAX_TABLES:
                    raise ValueError('ТаблицаФормы: превышен предел элементов таблиц')
                item = BSLFormTable(self._form, item_name)
            else: raise TypeError('Форма: поддерживаются ПолеФормы, КнопкаФормы и ТаблицаФормы')
        self._form._session._allocated += 1
        self._values[key] = item
        return item
    @property
    def _bsl_value_add(self):
        from yadinassi.execution.direct.python_direct_form_objects import bind_model_method
        return bind_model_method(self, BSLFormCollection.add)

    _bsl_value_add_args = _bsl_proc_add = _bsl_proc_add_args = _bsl_value_add

    def find(self, item_name): self._check(); return self._values.get(name(item_name).casefold())
    @property
    def _bsl_value_find(self):
        from yadinassi.execution.direct.python_direct_form_objects import bind_model_method
        return bind_model_method(self, BSLFormCollection.find)

    _bsl_proc_find = _bsl_value_find

    def count(self): self._check(); return Decimal(len(self._values))
    def delete(self, item):
        self._check(True)
        if not self._commands and self._form._layout:
            raise ValueError('Форма: структура конфигурации неизменяема')
        if type(item) not in (BSLFormField, BSLFormButton, BSLFormTable, BSLFormCommand) or item._form is not self._form or self._values.get(item.name.casefold()) is not item:
            raise ValueError('Форма: чужой или удаленный объект')
        if self._commands and any(type(x) is BSLFormButton and x.command_name.casefold() == item.name.casefold() for x in self._form.items._values.values()):
            raise ValueError('Форма: команда используется кнопкой')
        del self._values[item.name.casefold()]; item._removed = True

    @property
    def _bsl_proc_delete(self):
        from yadinassi.execution.direct.python_direct_form_objects import bind_model_method
        return bind_model_method(self, BSLFormCollection.delete)

    def get_member(self, member):
        self._check()
        if member.casefold() in self._values: return self._values[member.casefold()]
        return super().get_member(member)
    def __iter__(self): self._check(); return iter(tuple(self._values.values()))


class BSLFormItems(BSLFormCollection):
    pass


class BSLFormCommands(BSLFormCollection):
    def __init__(self, form): super().__init__(form, True)


class _FormScalarData(dict):
    """Owned scalar cache; detached copies remain ordinary dictionaries."""

    def __init__(self, data):
        super().__init__(data)
        self.text_size = sum(len(value) for value in self.values() if type(value) is str)

    def __setitem__(self, key, value):
        old = self.get(key)
        change = (len(value) if type(value) is str else 0) - (len(old) if type(old) is str else 0)
        super().__setitem__(key, value)
        self.text_size += change

    def update(self, changes):
        # The form's configured write continuation installs a validated
        # projection through this private dictionary API.
        for key, value in changes.items():
            self[key] = value



class BSLClientApplicationForm(_Owned):
    _methods = _methods(('change_attributes', False, 'ChangeAttributes ИзменитьРеквизиты'),
                        ('get_attributes', True, 'GetAttributes ПолучитьРеквизиты'),
                        ('set_action', False, 'SetAction УстановитьДействие'))
    EVENTS = {'oncreateatserver': ('server', 2), 'onopen': ('client', 1),
              'beforeclose': ('client', 4), 'onclose': ('client', 1)}
    EVENT_NAMES = {'присозданиинасервере':'oncreateatserver','приоткрытии':'onopen',
                   'передзакрытием':'beforeclose','призакрытии':'onclose'}
    def __init__(self, session):
        self._session = session; self._attributes = {}; self._data = {}; self._tables = {}; self._static = set()
        self._host_readonly = frozenset()
        self._layout = (); self._layout_parents = {}
        self.items = BSLFormItems(self); self.commands = BSLFormCommands(self)
        self.actions = {}; self.title = ''
    @property
    def _data(self):
        return self._scalar_data

    @_data.setter
    def _data(self, data):
        # A validated detached replica already owns its counters. Whole
        # document/host installs and rollback dictionaries rebuild once.
        self._scalar_data = data if type(data) is _FormScalarData else _FormScalarData(data)

    def _check(self, server=False):
        if self._session.closed: raise ValueError('Форма закрыта')
        if not self._session._busy: raise ValueError('Форма: нет активного обработчика')
        if not self._session.interpreter._has_module_context: raise ValueError('Форма недоступна без контекста')
        if server and self._session.interpreter.execution_context != 'server': raise ValueError('Форма: операция доступна только на сервере')
    def _bind(self, handler, side, arity): return self._session._bind(name(handler), side, arity)
    @property
    def _bsl_proc_close(self):
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        from yadinassi.execution.direct.python_direct_form_objects import ACTIVE_EVENT

        event = ACTIVE_EVENT.get()
        if type(self) is not BSLClientApplicationForm or event is None or event.session.form is not self:
            raise BoundaryViolation('Close requires the current owned form event')
        return event.resolve_member(self, 'close')

    def get_method(self, method):
        if method.casefold() in ('close', 'закрыть'):
            from yadinassi.types.values import HostFunction
            return HostFunction(method, self._session.request_close, returns_value=False)
        return super().get_method(method)
    def set_action(self, event_name, handler):
        self._check(True); event = text(event_name, MAX_NAME).casefold()
        event = self.EVENT_NAMES.get(event, event)
        if event not in self.EVENTS: raise ValueError('Форма: событие пока не поддерживается')
        self._bind(handler, *self.EVENTS[event]); self.actions[event] = handler
    def get_attributes(self, path=''):
        self._check(True)
        if text(path, MAX_NAME): raise ValueError('Форма: вложенные реквизиты пока не поддерживаются')
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray
        return PlainArray(a._copy(self._session) for a in self._attributes.values())
    def change_attributes(self, added=None, removed=None):
        self._check(True)
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray
        def items(value):
            kind = type(value)
            if value is None:
                return ()
            if kind is BSLArray:
                value = value.items
            elif kind is not PlainArray:
                raise TypeError('Форма: ожидается ограниченный Массив')
            if len(value) > MAX_ATTRIBUTES:
                raise TypeError('Форма: ожидается ограниченный Массив')
            return value
        added, removed = items(added), items(removed)
        attrs = self._attributes.copy(); data = self._data.copy()
        for key in removed:
            key = name(key).casefold()
            if key not in attrs or key in self._static: raise ValueError('Форма: реквизит нельзя удалить')
            if any(type(item) is BSLFormField and item.data_path.casefold() == key for item in self.items._values.values()): raise ValueError('Форма: реквизит связан с полем')
            del attrs[key]; del data[key]
        for attr in added:
            if type(attr) is not BSLFormAttribute: raise TypeError('Форма: требуется РеквизитФормы')
            key = attr.name.casefold()
            if key in attrs or key in self._tables or key in self._session.reserved_names or len(attrs) >= MAX_ATTRIBUTES: raise ValueError('Форма: имя занято или превышен предел')
            require_scope(attr.value_type, self._session)
            default_length = 0 if is_reference(attr.value_type) else int(attr.value_type.string_qualifiers.length)
            if sum(len(x) for x in data.values() if type(x) is str) + self._table_text_size() + default_length > MAX_TOTAL_TEXT:
                raise ValueError("Форма: превышен предел данных")
            attrs[key] = attr._copy(); data[key] = adjust_form_value(attr.value_type)
        allocated = len(added)
        if self._session._allocated + allocated > MAX_ALLOCATED: raise ValueError("Форма: превышен предел созданных объектов")
        self._session._allocated += allocated
        self._attributes, self._data = attrs, data
    def _table_text_size(self):
        from .form_tables import table_text_size
        return table_text_size(self)
    def get_member(self, member):
        self._check(); key = member.casefold()
        if key in self._tables: return self._tables[key]
        if key in self._data: return self._data[key]
        if key in ('items','элементы'): return self.items
        if key in ('commands','команды'): return self.commands
        if key in ('title','заголовок'): return self.title
        return _FileMethods.get_member(self, member)
    def set_member(self, member, value):
        self._check(); key = member.casefold()
        if key in self._host_readonly:
            raise ValueError("host-owned form attribute is read-only")
        if key in self._attributes:
            kind = self._attributes[key].value_type
            if is_reference(kind) and not kind.scope.server:
                raise ValueError("client reference fields are read-only")
            value = adjust_form_value(kind, value)
            data = self._scalar_data
            old = data[key]
            total = data.text_size - (len(old) if type(old) is str else 0)
            total += len(value) if type(value) is str else 0
            if total + self._table_text_size() > MAX_TOTAL_TEXT: raise ValueError('Форма: превышен предел данных')
            # The committed total is already known; don't compute the scalar
            # delta again through the backing dict's general write API.
            dict.__setitem__(data, key, value)
            data.text_size = total
        elif key in self._tables: raise ValueError('ТаблицаФормы: замена коллекции запрещена')
        elif key in ('title','заголовок'): self.title = text(value, 1024)
        else: return super().set_member(member, value)
