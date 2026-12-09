Перем Marks;

Функция DateReceiver()
    Marks = Marks + "R";
    Возврат Дата(2024, 2, 29);
КонецФункции

Функция KeySide()
    Marks = Marks + "K";
    Возврат 0;
КонецФункции

Функция ValueSide()
    Marks = Marks + "V";
    Возврат 1;
КонецФункции

Процедура ObserveAssignment()
    Marks = "";
    Outcome = "returned";
    Попытка
        DateReceiver()[KeySide()] = ValueSide();
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Сообщить("date.assignment-direct: " + Outcome + ";" + Marks);
КонецПроцедуры

Процедура ShowNumber(Знач Label, Знач N)
    Попытка
        Сообщить(Label + ": " + ЗначениеВСтрокуВнутр(N));
    Исключение
        Сообщить(Label + ": " + "{""U""}");
    КонецПопытки;
КонецПроцедуры

Процедура ObserveWideCounter(Знач Natural)
    Label = "counter.capped-form";
    Если Natural Тогда Label = "counter.natural"; КонецЕсли;
    Count = 0;
    Outcome = "ended";
    I = Неопределено;
    Trace = Новый Массив;
    Попытка
        Для I = 99999999999999999999999999999999999999 По 100000000000000000000000000000000000001 Цикл
            Count = Count + 1;
            Если Count = 4 Тогда
                Outcome = "guard-at-four";
                Прервать;
            КонецЕсли;
            Trace.Добавить(I);
            Если Не Natural И Count = 3 Тогда
                Outcome = "explicit-break";
                Прервать;
            КонецЕсли;
        КонецЦикла;
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Для N = 1 По 3 Цикл
        Value = Неопределено;
        Если N <= Trace.Количество() Тогда Value = Trace[N-1]; КонецЕсли;
        ShowNumber(Label + "." + Строка(N), Value);
    КонецЦикла;
    Сообщить(Label + ".status: " + Outcome + ";" + Строка(Count));
    ShowNumber(Label + ".final", I);
КонецПроцедуры

Процедура ObserveSingleCounter()
    Count = 0;
    Outcome = "ended";
    I = Неопределено;
    Trace = Новый Массив;
    Попытка
        Для I = 99999999999999999999999999999999999999 По 99999999999999999999999999999999999999 Цикл
            Count = Count + 1;
            Если Count = 2 Тогда
                Outcome = "guard-at-two";
                Прервать;
            КонецЕсли;
            Trace.Добавить(I);
        КонецЦикла;
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Value = Неопределено;
    Если Trace.Количество() = 1 Тогда Value = Trace[0]; КонецЕсли;
    ShowNumber("counter.one.1", Value);
    Сообщить("counter.one.status: " + Outcome + ";" + Строка(Count));
    ShowNumber("counter.one.final", I);
КонецПроцедуры

Процедура ObserveItemPicture(Знач Label, Знач Item)
    P = Неопределено;
    Readable = Ложь;
    Попытка
        P = Item.Картинка;
        Readable = Истина;
    Исключение
    КонецПопытки;
    Kind = "unavailable";
    TypeState = "unavailable";
    Если Readable Тогда
        Попытка
            Если ТипЗнч(P) = Тип("Картинка") Тогда TypeState = "picture";
            ИначеЕсли P = Неопределено Тогда TypeState = "undefined";
            Иначе TypeState = "other"; КонецЕсли;
        Исключение
        КонецПопытки;
        Попытка
            Если P.Вид = ВидКартинки.Пустая Тогда Kind = "empty";
            Иначе Kind = "nonempty"; КонецЕсли;
        Исключение
        КонецПопытки;
    КонецЕсли;
    Сообщить(Label + ": " + TypeState + ";" + Kind);
КонецПроцедуры

Процедура ObservePictures()
    L = Новый СписокЗначений;
    ObserveItemPicture("picture.default", L.Добавить(1));
    Попытка
        ObserveItemPicture("picture.undefined", L.Добавить(2,"",Ложь,Неопределено));
    Исключение
        Сообщить("picture.undefined: add-rejected;unavailable");
    КонецПопытки;
    Попытка
        ObserveItemPicture("picture.add-nonempty", L.Добавить(3,"",Ложь,БиблиотекаКартинок.Форма));
    Исключение
        Сообщить("picture.add-nonempty: add-rejected;unavailable");
    КонецПопытки;
    Offset = L.Количество();
    Попытка
        ObserveItemPicture("picture.insert-nonempty", L.Вставить(Offset,4,"",Ложь,БиблиотекаКартинок.Форма));
    Исключение
        Сообщить("picture.insert-nonempty: insert-rejected;unavailable");
    КонецПопытки;
    Attempt = "returned";
    Попытка
        L.Добавить(5,"",Ложь,"not-a-picture");
    Исключение
        Attempt = "rejected";
    КонецПопытки;
    Сообщить("picture.string: " + Attempt + ";" + Строка(L.Количество()));
КонецПроцедуры

Сообщить("light-remaining-v1");
ObserveAssignment();
ObserveSingleCounter();
ObserveWideCounter(Истина);
ObserveWideCounter(Ложь);
ObservePictures();
Сообщить("light-remaining-done");
