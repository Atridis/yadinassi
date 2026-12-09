# Неподдерживаемые объекты

Текущие границы встроенного объектного API Yadinassi. Поддерживаемые коллекции,
типы и функции перечислены в [supported_syntax.md](supported_syntax.md), история
реализации — в [features.md](features.md). Базовый синтаксис и описание примитивных
типов в этот справочник не входят.

Ниже приведены основные отсутствующие семейства объектов, а не исчерпывающий
каталог платформы 1С. Наличие имени в документации 1С не делает его доступным
в Yadinassi. Список не является планом выпуска и не обещает сроков реализации.

## Границы потокового текстового обмена

Обычные TextReader/TextWriter и JSON/XML stream-overloads поддержаны в
[ограниченном профиле](docs/text-json-xml-streams.md). Точное нативное read-ahead,
ownership/flush и BOM на произвольной позиции не заявлены; async/Begin и чужие
host/nonseekable/network streams не поддержаны. Ниже исторические общие
исключения для потоков не отменяют этот явно перечисленный срез.

## Границы расширенного JSON

Даты и обычные функции преобразования/восстановления поддержаны в
[ограниченном прикладном профиле](docs/json-value-conversion.md). Не поддержаны
асинхронные обработчики, XDTO/перенос настроек, дробная точность дат и
неоднозначные местные времена, отмена неименованного корня/элемента массива,
`SerializeArraysAsObjects=True` и новые `ReadJSONValue/WriteJSONValue`.
Неоднозначные места официальной документации не выдаются за нативный паритет.

## Границы описаний оповещения

Обычные клиентские `ОписаниеОповещения / CallbackDescription` и `RunCallback`
поддержаны. Пока не реализованы обработчики ошибок асинхронных платформенных
операций, формы и модальные диалоги, сетевой/серверный перенос и сериализация
описаний. Неподдержанная конфигурация обработчика ошибки отклоняется явно.
[Контракт семейства](docs/callback-language.md).

## Объекты информационной базы

Собственная база SQLite поддерживает только явно описанный срез справочников
и официального XML-импорта. Не поддержаны внутренние форматы `.1CD`, CF/DT,
CONFIG/PARAMS/DBNames; их reader/API и экспериментальные маршруты удалены.
Это намеренная смена backend, не совместимость с файловой базой 1С.

За пределами поддержанных [непроводимых документов](docs/sqlite-document-lifecycle.md)
и [независимых непериодических регистров](docs/sqlite-information-registers.md)
и явного [периодического профиля v9](docs/periodic-information-registers.md)
остаются подчинённые регистры, произвольные параметры виртуальных таблиц, проведение,
иерархия элементов без групп, владельцы, составные типы и бизнес-процессы.
Иерархия групп/элементов поддержана только явным профилем
[`groups_v1`](docs/catalog-hierarchy.md), не как универсальная совместимость. Произвольные
обработчики конфигурации, права и автоматическое поведение метаданных не
должны молча обходиться: неподдержанная семантика препятствует активации.
Сохранённый XML/BSL не равнозначен исполненной конфигурации.

`--user` / `--psw`, сеанс живой 1С и нативный формат строки `File=` не
поддержаны. [Граница SQLite и пути](docs/file-database-context.md).
Обычные автономные коллекции, системные перечисления и BSL-функции
сохраняют свой отдельно описанный профиль совместимости.

## Интерфейс и прикладные документы

- Полная модель управляемых/обычных форм, диалоги, стандартная запись и визуальная совместимость.
  Подготавливаемый скалярный headless срез описан в [docs/form-runtime.md](docs/form-runtime.md);
  автоматические native события и перенос ссылок форм ещё не подтверждены.
- `ТабличныйДокумент`, его области, оформление, печать и работа с макетами.
- `ДвоичныеДанные`, `Картинка` и прикладные объекты
  представления/хранения документов.

Консольный вывод через `Сообщить` не предоставляет интерфейсных объектов 1С.

## Другие отсутствующие автономные объекты

Их отсутствие не связано само по себе с необходимостью информационной базы,
но в текущей реализации этих типов и их методов нет:

- Полная нативная совместимость `ДеревоЗначений`: локальное ограниченное ядро
  описано в [docs/value-tree-core.md](docs/value-tree-core.md); UI, сериализация
  и непроверенные крайние случаи пока не поддержаны. `Copy()` имеет ограниченную
  нативно подтверждённую реализацию; параметры/фильтры Copy и совместимость всех
  произвольных объектов в ячейках не подтверждены, см. [границы](docs/value-tree-copy-runtime.md).
  Для Rows.Total поддержаны только явно измеренные семейства описаний типов;
  прочие типы/объединения и преобразования рекурсивного флага отклоняются.
- Неописанные варианты `ОписаниеТипов` и проверки/приведения составного типа.
- `ХранилищеЗначения`: Deflation и типизированные таблицы поддержаны в [ограниченном локальном профиле](docs/value-storage-typed-compression.md). Физический формат 1С, codecs, произвольные типы конфигурации и межконтекстная передача пока не поддержаны; native-сохранение всех метаданных и индексов не заявлено.
- `УникальныйИдентификатор` / `UUID`: расширенные/versioned конструкторы, составное/копируемое/квалифицированное ОписаниеТипов, typed cells, вложенные codecs, обратное чтение internal Type-record и межконтекстная передача не поддерживаются. [Измеренный скалярный срез](docs/uuid-native-alignment.md).
- `Файл`, потоки, чтение/запись текста и двоичных данных как объекты языка 1С.
- `ЧтениеXML`, `ЗаписьXML`, DOM и XDTO. JSON имеет отдельную ограниченную реализацию, см. ниже.
- FTP/почтовые соединения и сообщения, веб-сервисы, COM и внешние компоненты.
- HTTP: обычный bounded sync checkpoint реализован, native parity пока не установлена;
  явный verified TLS/Basic/Bearer/HTTP proxy/CONNECT имеет [локальную реализацию](docs/secure-http-transport.md);
  mTLS, OS/challenge auth, HTTPS proxy, redirect follow/async остаются !todo.
- Для `Символы / Chars` не предоставляются конструктор, перечисление,
  отражение, тип/строковое представление/кодек самого пространства или свойства
  за пределами шести описанных строковых констант.

Наличие запуска файлов и импорта модулей в интерпретаторе не означает наличие
объектного файлового API 1С. Аналогично `XMLСтрока`/`XMLЗначение` не предоставляют
XML-парсер, а внутренняя сериализация не предоставляет JSON или формат `ХранилищеЗначения`.

## Частичная поддержка уже имеющегося API

- `ТекстовыйДокумент / TextDocument` имеет ограниченный in-memory API и
  [локальный файловый Read/Write](docs/text-document-files.md) без нового native-паритета.
  Потоки, UI, свойства кодировок, async-методы, codecs, ОписаниеТипов/typed cells,
  ValueIsFilled и межконтекстная передача отсутствуют. Неизмеренные преобразования,
  отрицательные/дробные индексы, отдельные суррогаты и CR/конечный LF в аргументах
  AddLine/InsertLine/ReplaceLine отклоняются как границы локального subset,
  не как утверждения о нативных ошибках.
  [Наблюдения и границы](docs/text-document-native-alignment.md).

Отсутствующий тип следует отличать от ограничения уже реализованного объекта
или функции. Точные доступные конструкторы и методы приведены в
[supported_syntax.md](supported_syntax.md). В частности:

- У поддержанной `ТаблицаЗначений` отсутствует `ВыбратьСтроку / ChooseRow`.
  Индексы, сортировка и группировка реализованы в пределах [features.md](features.md).
  Не поддержаны чужие строки другой схемы, пустые элементы и пробелы в непустых
  списках колонок, произвольные преобразования составных типов. Пропуски аргументов
  не разрешены у вычисляемых приемников. Кодек ограничен каноническими снимками
  версии 9: исторические ID и восстановление графа компонентов не заявлены.
  Отдельные строки, колонки, коллекции колонок и индексов, индексы при чтении
  дают `Неопределено`.
- У `СписокЗначений` не поддержаны интерфейсный выбор и диалоги
  пометок, изменение `ТипЗначения`/`ДоступныеЗначения` и
  `ФорматированнаяСтрока / FormattedString`. У элемента доступна пустая
  `Картинка / Picture` с полем `Вид / Type`; непустые изображения,
  библиотека картинок и запись этого свойства не поддержаны.
- Для списка значений не заявлены передача полей отдельно восстановленного
  элемента по ссылке,
  GetID отдельно восстановленного кодеком элемента,
  поведение после освобождения владеющего списка и изменение
  состава при активном обходе. Преобразования аргументов ограничены описанными
  в [features.md](features.md); произвольные формы не поддержаны. Перемещение
  чужого элемента ограничено наблюдаемым смещением `+1` при двух или трех
  элементах приемника и еще существующем чужом владельце; строка/булево вместо
  числового смещения не принимаются. Общего правила для остальных размеров
  и смещений нет.
- Кодек списка значений принимает только подтвержденную внутреннюю форму
  с пустым описанием типов и стандартной пустой картинкой. Произвольные ограничения,
  картинки, графы ссылок и неизвестные варианты потока не поддержаны.
- Фиксированные коллекции не обеспечивают универсальную глубокую неизменяемость
  всех вложенных объектов; циклическая конвертация вложенных массивов не поддержана.
- Изменение состава структуры или соответствия во время обхода не поддержано.
- `ЗаполнитьЗначенияСвойств` не принимает произвольные объекты платформы,
  ссылки, менеджеры, выборки, формы, регистры или целые коллекции как endpoints.
  Native-паритет Windows и metadata-backed объектов/табчастей не заявляется;
  измеренный Linux-профиль ordinary rows не распространяется на них. Сложные
  parser corners и multiple/mixed missing Exclude остаются ограничены.
  Поддержанные built-in объекты и строки, readonly поля, списки и отдельный
  исторический профиль структур описаны в [контракте](docs/property-transfer.md).
- `ЗначениеЗаполнено` пока не принимает служебные типы, значения и пространства
  системных перечислений.
- `НаправлениеПоиска` не имеет конструктора, изменяемых свойств, индексного доступа
  или числового приведения. Тип пространства доступен через `ТипЗнч`, но не через
  `Тип("ПеречислениеНаправлениеПоиска")` / `Type("EnumSearchDirection")`.
- `СтрНайти` принимает все пять параметров, но не числовые или текстовые заменители
  направления. Правило пустой подстроки для непроверенных сочетаний аргументов
  обобщает нативные наблюдения; исчерпывающая совместимость с 1С не заявляется.
- `НСтр / NStr` не определяет язык конфигурации/пользователя и не читает ОС,
  `/L` или локаль. Его фиксированное standalone-умолчание `ru` — локальная
  политика, не универсальное правило 1С. Управление языками, общий Unicode-
  синтаксис кодов и преобразование объектов не поддержаны. Числовой язык не
  имеет положительного нативного свидетельства приведения; границы грамматики,
  скаляров и ресурсов описаны в [контракте NStr](docs/nstr-runtime.md).
- Двоичные/шестнадцатеричные преобразования не предоставляют неявного
  приведения произвольных типов, знаковой или дробной записи. Их локальные
  пределы ресурсов не являются подтверждением нативной безграничной разрядности.
- Математические функции не обещают универсального совпадения округления
  с 1С для всех аргументов и платформ. Область локальной модели преобразования
  и ресурсные пределы целой степени описаны в `supported_syntax.md`.
- Часовые пояса сеанса/информационной базы, преобразование между произвольными
  именованными часовыми поясами и локализованный разбор дат не поддержаны. `МестноеВремя`/`УниверсальноеВремя` поддержаны только для явно
  заданного фиксированного GMT-смещения с сохранением дробных тиков: пропуск
  пояса, `Неопределено` и именованные пояса отклоняются. Нативное
  переполнение этих функций не заявлено. Три функции системных часов работают в рамках автономного процесса
  и имеют явно ограниченную точность выборки; см. `supported_syntax.md`. Календарные периоды, сдвиги месяцев и нумерация дней/недель
  перечислены в `supported_syntax.md`; ISO-нумерация недель не предоставляется.
- `Формат / Format` имеет [ограниченные числовые и Boolean параметры](docs/format-numbers-runtime.md)
  и [расширяемый фиксированный русский профиль дат](docs/localized-date-formatting.md).
  Произвольные локали, региональные настройки сеанса/базы, переполнение числовой
  ширины и сложные шаблоны с несколькими заполнителями не поддержаны.
  Текстовые названия и 12/24-часовые токены ограничены фиксированным русским
  профилем и подтверждёнными случаями; произвольное поведение других локалей не заявлено.
  Не заявлены неограниченная длина/точность, приведение произвольных объектов
  или форматирование непроверенных граничных состояний Date. Ресурсные ограничения
  UTF-16, дробных разрядов и группировки являются локальной политикой, не пределами 1С.
- Непроверенные выходы `AddMonth` и `EndOfWeek` за диапазон Date отклоняются.
  Три точные граничные пробы допускают лишь скалярную внутреннюю запись и тип:
  их арифметика, сравнение, строка, заполненность, компоненты, календарные функции,
  ключи и вложенная сериализация не поддержаны. Запись крайней даты не доказывает
  насыщение или циклическое преобразование скрытых тиков; подробные границы
  указаны в `supported_syntax.md`.
- `Null` поддержан как автономное специальное значение, но не предоставляет
  базу данных, язык запросов, SQL-преобразование или SQL-логику с тремя значениями.
- XML-даты вне описанной канонической ASCII-грамматики (в том числе локализованные
  формы, час `24`, високосная секунда `60`, смещения за ±14:00) не заявлены.
  Выходы UTC/локальной даты за 0001–9999 и непроверенные граничные преобразования
  отклоняются. Совпадение исторических правил IANA и Windows для всех лет не
  обещается. Для числа не заявлены произвольные хвосты и Unicode-пробелы;
  для `Null` и `Неопределено` не заявлено чтение непустой строки.
- Глобальная функция `УдалитьНедопустимыеСимволыXML` не предоставляется:
  это метод `ОбработкаСтрокиXML`. Соседние методы менеджера не реализованы.
- Внутренний кодек не поддерживает циклические графы, неизвестные типы/теги
  и произвольные внутренние потоки платформы. Пространства системных перечислений
  не восстанавливаются как объекты: их нативное обратное чтение дает `Неопределено`;
  отдельные значения и записи их типов поддержаны.

Полный глобальный контекст 1С не реализован: наличие отдельной функции или
объекта не означает наличие соседних функций, всех перегрузок или методов.
Расширения, подключенные приложением через Python API, не меняют этот список
встроенных возможностей.

Квалификаторы: не поддержаны непроверенные преобразования Boolean/Null/Undefined,
отрицательные дробные количества и отрицательная дробная разрядность, произвольные
объекты Python и значения другого перечисления в параметрах ограничений.
Обход новых пространств `ДопустимыйЗнак`, `ДопустимаяДлина`, `ЧастиДаты` пока
не заявлен. Самостоятельные двоичные квалификаторы не добавляют тип/значения
`ДвоичныеДанные`, их приведение или запись в составе описания двоичного типа.

ОписаниеТипов: не поддержаны произвольные объектные типы, смешанные наборы Null,
одновременное добавление и удаление одного типа, неподтвержденные варианты выбора
типа при составном приведении и преобразования за пределами `features.md`.
Квалификаторы отсутствующего числового/строкового/датового типа с нестандартными
настройками отклоняются, в том числе после удаления типа из копии. Использование
описания типов как ключа соответствия пока отклоняется: равенство дескрипторов
не доказывает правила нативного поиска ключа. Обход новых перечислений,
`ЗначениеЗаполнено` для новых объектов и имена типов их пространств не заявлены.

### Границы сортировки списка значений

`НаправлениеСортировки / SortDirection`, `SortByValue` и `SortByPresentation`
поддержаны в пределах 27 наблюдений владельца. Не поддержаны UI, CompareValues,
произвольные локали и текст за пределами описанного репертуара, смешение простых
значений с объектами/значениями Тип/перечислением, непустые объекты и объекты кроме Массив/Структура,
значения Тип кроме Строка/Число и перечисления кроме SortDirection.
TypeOf и кодек пространства SortDirection не заявлены; GUID пространства
не угадывается по GUID значения. Подробности: [features.md](features.md).

## Границы асинхронности

Асинхронные UI/network/file API, серверные Async-подпрограммы, перенос Promise
между клиентом и сервером, публичный конструктор/разрешение/сериализация Promise
и непосредственный Await в строках Eval/Execute не поддерживаются.
Клиентское ядро языка описано в [docs/async-language.md](docs/async-language.md).


## Ограничения автономных директив

Профили препроцессора, кроме `standalone` и `managed-thick-file`, произвольные
defines/таблицы истинности, мобильные символы, `AtClientAtServer` /
`НаКлиентеНаСервере` и `ClientAtServer` как символы `#Если` не поддержаны.
Распознавание пяти application-символов как ложных в `standalone` не означает
поддержку тонкого/веб-/толстого клиента или внешнего соединения.
Явный `managed-thick-file` ограничен измеренной таблицей компиляции managed
thick file на Linux 8.3.27.1508. Он не эмулирует UI, формы или общий клиентский
runtime, не заявляет Windows native parity и не выбирает профиль по ОС,
`native_target`, наличию базы или текущей стороне исполнения. Одновременная
истинность `Client` и `Server` не разрешает вызов клиентской подпрограммы с
сервера и не меняет доступность builtins. `Eval` / `Execute` не принимают препроцессор.

Контекстная командная `&НаКлиентеНаСервере` не поддержана. Для поддержанной
`&НаКлиентеНаСервереБезКонтекста` пока исключены Async-объявления и вызовы
через module receiver, включая импортированные экспортные методы. Это границы
текущего автономного subset, а не универсальные native запреты; формы и RPC
не реализованы. [Точный scope](docs/dual-directive-measurement.md).

## Неподтвержденные операции ДереваЗначений

После bounded Rows.Find/FindRows/UnloadColumn/LoadColumn, Copy(), Rows.Total() и Rows.Move()
остаются неподдержанными UI-выбор, сериализация внутренним
форматом/XML и transport. Copy поддерживает только вызов без аргументов;
параметры и фильтры копирования остаются вне поддержанного subset. В Rows.UnloadColumn и Rows.LoadColumn отдельно поддержано усечение
конечного числового селектора к нулю; [точный срез](docs/value-tree-unload-column-runtime.md).
В остальных индексных операциях не допускаются дробные, отрицательные и выходящие за
границы индексы, зарезервированные имена колонок Rows/Parent (и RU-аналоги),
доступ к удаленным строкам. Удаление последней колонки по индексу или объекту
колонки измерено для Linux; удаление последней колонки по имени в непустом
дереве остаётся ограничено. См. [границы Delete](docs/value-tree-columns-delete.md).
Очистка колонок непустого дерева отдельно поддержана для измеренной Linux-цели;
точные lifetime-границы и legacy-поведение остальных целей описаны в
[Columns.Clear](docs/value-tree-columns-clear.md). Это защитные ограничения Yadinassi, **не**
утверждения о поведении 1С. См. [docs/value-tree-core.md](docs/value-tree-core.md).

Для Rows.FindRows пока не поддержаны Date/UUID/Type/TypeDescription/object keys,
прочие строковые recursion flags и optional comma holes. Числовые флаги вне
измеренного 1 — документированное локальное расширение, не universal native
coercion claim. [Поиск: scope и ограничения](docs/value-tree-findrows-runtime.md).

Для Rows.Find не поддержаны значения Date/UUID/Type/TypeDescription/коллекции/объекты,
флаги кроме Boolean, Числа 1 и строки "True", непустой список колонок без имен
и прочие неизмеренные преобразования. [Границы bounded Find](docs/value-tree-find-runtime.md).

Rows.Sort имеет только bounded numeric implementation для явной interpreter-цели
`linux-8.3.27.1508`: Windows-цель, строковые/смешанные ключи, CompareValues,
неизмеренные преобразования флага, повторные имена и прочие направления
остаются неподдержанными. [Точные границы и native evidence](docs/value-tree-sort-runtime.md).

### JSON family remaining scope

Advanced date conversion and revival callbacks, XDTO/application objects,
advanced quote/escape settings, comments/non-standard input,
reader CurrentLine/CurrentPosition and exact malformed-input diagnostics remain unsupported. The ordinary
reader/writer and collection workflows are described in [JSON family](docs/json-family.md).

### File I/O remaining scope

Async methods, sharing locks, recursive deletions,
wildcard deletion, remote URL schemes, permission setters and exotic codecs
remain unsupported; `!todo` marks deferred corners. TextReader currently takes
a bounded file snapshot, not a live exclusive OS lock. Type codecs/transport
are not provided. [Full scope](docs/file-io-family.md).

### XML reader/writer boundary after the ordinary workflow block

The broad legacy XML exclusion does not include the ordinary reader/writer subset
listed in [docs/xml-workflow-family.md](docs/xml-workflow-family.md). DOM, XDTO,
XSD/schema validation, DTD/entity declarations and external resolution,
XML 1.1, `XMLAttributeType`, full Unicode-name ranges and unchecked malformed
WriteRaw fragments remain unsupported (`!todo`). Internal serialization is
explicitly rejected. The ordinary subset has a source-bound native XML33 capture and exact corrected
replay. This does not imply parity outside those scenarios; final CI is pending.


### Binary stream workflow remaining scope

The ordinary BinaryDataBuffer/MemoryStream/FileStream workflow is implemented
locally; native calibration is pending. Async/Begin methods, DataReader/DataWriter,
FileStreamsManager, buffer Split/bitwise operations and broad string/hex/base64
buffer-conversion APIs remain unsupported. Fixed-buffer stream SetSize changes,
cross-process file-sharing/locking semantics, exact OS errors and sparse-file
behavior are deferred with `!todo`. Internal serialization is explicitly rejected.
See [binary stream scope](docs/binary-stream-family.md).

## Ограничения regex-семейства

Полная совместимость PCRE/нативного regex-движка не заявлена. `!todo`: обратные
ссылки в шаблоне, lookaround, именованные группы, inline flags, Unicode property
escapes, atomic/possessive/conditional/recursive расширения и XML/XDTO-сериализация
результатов явно не поддерживаются. Они не передаются неограниченному Python `re`.
Превышение finite-budget — catchable error без частичного результата. Native40
для ordinary Unicode/UTF-16, групп, направления и `$`-замен пока ожидается;
см. [точные пределы](docs/regex-family.md).
## ZIP family boundaries

The [new ordinary ZIP family](docs/zip-family.md) does not support passwords or
encryption, multipart/overbudget ZIP64, BZIP2, exotic filename encoding, native
unsafe/duplicate-name normalization, or restoring permissions/attributes.
Windows extraction is temporarily unsupported rather than using an unanchored
pathname fallback. Native ordinary semantics and independent safety readiness
remain pending; this is not complete cross-platform ZIP compatibility.

### DataReader / DataWriter boundaries

The bounded ordinary data-I/O family is a local implementation checkpoint, not
full native parity. Async/Begin, exotic/stateful ICU encodings, malformed-byte
substitution, public ReadDataResult construction/internal codecs/typed cells and
arbitrary host/nonseekable streams remain unsupported (`!todo`). Floating-point
read/write methods are not in the pinned official family API. Existing local
file authority is not a filesystem sandbox; no new network/device access is
provided. See [exact scope](docs/data-io-family.md).

## DataHashing remaining scope

!todo Explicit zero-count stream Append is unsupported pending native semantics; the original native workflow terminated before case27 emitted a record. Omitted Count on an empty stream is a separate ordinary supported workflow.

No custom/async streams, internal hash-state codec, authentication/password-storage API, thin/web compatibility claim, or arbitrary provider fallback. Per-append16MiB and total64MiB implementation caps are explicit; native ordinary40 calibration pending. `!todo` unmeasured coercions and rare platform behavior. [Details](docs/data-hashing-family.md).

!todo Base64String line folding: native SHA512 capture shows CRLF after64 encoded characters, while the current general Base64String API emits unwrapped text. Hashing measurements normalize only that exact observed separator for digest comparison; general line-folding parity is not claimed.


### DOM: границы нового обычного семейства

Ограниченное обычное DOM-дерево теперь описано в [DOM family](docs/dom-family.md); его native40-паритет ещё не подтверждён. XPath/XSD/HTML/XDTO, DTD/entities, DOMConfiguration, ReadWithContext, automatic-prefix/reconcile, traversal filters, user data, attribute-child trees, codecs и XML1.1 остаются неподдержанными.

### XDTO: explicit subset rather than full XSD support

The earlier blanket XDTO exclusion is superseded only by
[the bounded ordinary family](docs/xdto-family.md). Imports/includes, network
resolution, DTD/entities, recursive/mixed/choice schemas, inheritance/facets,
full XMLSchema objects, XPath property selectors, callbacks and configuration
model loading remain unsupported. Native40 semantics are still provisional.

### Сообщения пользователю

Для `СообщениеПользователю` пока отсутствуют native-подтверждение, автоматическая
UI-привязка/навигация, очередь ПолучитьСообщенияПользователю, BSL-глобал привязки
форм, SetData для документов/регистров и передача самого объекта сообщения между
контекстами. TargetID сохраняется, но маршрутизация по нему не выполняется.
Структурированная локальная доставка описана в [контракте](docs/user-messages.md).

## Границы вложенных Query

После [типизированных membership-фильтров](docs/query-membership-filters.md)
не поддержаны коррелированные подзапросы, scalar SELECT-выражения, EXISTS, LIKE,
LATERAL, CROSS JOIN и запись через Query. Производные FROM/JOIN поддержаны
только в [закрытом типизированном профиле](docs/derived-query-sources.md). Массивы-параметры допускают
только однородные скалярные значения и Null, без вложенных коллекций.
