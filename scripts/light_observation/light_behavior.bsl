Перем Marks, ReceiverValue, Calls;

Функция Receiver()
    Marks = Marks + "R";
    Возврат ReceiverValue;
КонецФункции

Функция Later()
    Marks = Marks + "L";
    Возврат 0;
КонецФункции

Функция Arg()
    Calls = Calls + 1;
    Возврат 1;
КонецФункции

Процедура ObserveDate(Label, Statement)
    ReceiverValue = Дата(2024, 2, 29);
    Marks = "";
    Попытка
        Выполнить(Statement);
        Outcome = "returned";
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Сообщить(Label + ": " + Outcome + ";" + Marks);
КонецПроцедуры

Процедура ObserveJSON(Label, Statement)
    R = Новый ЧтениеJSON;
    R.УстановитьСтроку("[ ""first"", ""second"" ]");
    R.Прочитать();
    Calls = 0;
    Попытка
        Выполнить(Statement);
        Outcome = "returned";
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Попытка
        Если R.Прочитать() Тогда
            NextValue = R.ТекущееЗначение;
            Если NextValue <> "first" И NextValue <> "second" Тогда NextValue = "other"; КонецЕсли;
        Иначе
            NextValue = "eof";
        КонецЕсли;
    Исключение
        NextValue = "next-error";
    КонецПопытки;
    R.Закрыть();
    Сообщить(Label + ": " + Outcome + ";" + Строка(Calls) + ";" + NextValue);
КонецПроцедуры

Процедура ObserveGet(Label, Index, IsBracket)
    X = Новый СписокЗначений;
    X.Добавить(10);
    X.Добавить(20);
    Попытка
        Если IsBracket Тогда V = X[Index].Значение; Иначе V = X.Получить(Index).Значение; КонецЕсли;
        Если V = 10 Тогда Outcome = "first"; ИначеЕсли V = 20 Тогда Outcome = "second"; Иначе Outcome = "other"; КонецЕсли;
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Сообщить(Label + ": " + Outcome);
КонецПроцедуры

Процедура ObservePicture(Label, Statement)
    X = Новый СписокЗначений;
    Попытка
        Выполнить(Statement);
        AddState = "added";
    Исключение
        AddState = "rejected";
    КонецПопытки;
    FieldState = "not-read";
    Если X.Количество() = 1 Тогда
        Попытка
            K = X[0].Картинка;
            FieldState = "value";
            Если K = Неопределено Тогда FieldState = "undefined"; КонецЕсли;
        Исключение
            FieldState = "rejected";
        КонецПопытки;
    КонецЕсли;
    Сообщить(Label + ": " + AddState + ";" + FieldState + ";" + Строка(X.Количество()));
КонецПроцедуры

Процедура ObserveIteration()
    X = Новый СписокЗначений;
    X.Добавить(1);
    X.Добавить(2);
    Seen = "";
    Outcome = "ended";
    Попытка
        Для Каждого Item Из X Цикл
            Если Item.Значение = 1 Тогда X.Добавить(3); КонецЕсли;
            Seen = Seen + Строка(Item.Значение);
        КонецЦикла;
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Сообщить("list.live: " + Outcome + ";" + Seen + ";" + Строка(X.Количество()));
КонецПроцедуры

Процедура ObserveFor(Label, Hi)
    Count = 0;
    Seen = "";
    Outcome = "ended";
    Попытка
        Для I = Hi - 2 По Hi Цикл
            Count = Count + 1;
            Если Count > 4 Тогда Outcome = "bounded"; Прервать; КонецЕсли;
            Если I = Hi Тогда Seen = Seen + "E"; ИначеЕсли I < Hi Тогда Seen = Seen + "L"; Иначе Seen = Seen + "G"; КонецЕсли;
        КонецЦикла;
    Исключение
        Outcome = "rejected";
    КонецПопытки;
    Сообщить(Label + ": " + Outcome + ";" + Seen + ";" + Строка(Count));
КонецПроцедуры

Сообщить("light-native-v2");
ObserveFor("for.control", 3);
ObserveFor("for.max38", 99999999999999999999999999999999999999);
ObserveFor("for.above38", 100000000000000000000000000000000000001);
ObserveDate("date.read", "Result = Receiver()[Later()];");
ObserveDate("date.write", "Receiver()[Later()] = Later();");
ReceiverValue = Новый Массив;
ReceiverValue.Добавить(23);
Marks = "";
Value = Receiver()[Later()];
Если Value = 23 Тогда Сообщить("array.control: " + Marks + ";ok"); КонецЕсли;
ObserveJSON("json.control", "R.Прочитать();");
ObserveJSON("json.plain", "R.Прочитать(Arg());");
ObserveJSON("json.omit-leading", "R.Прочитать(,Arg());");
ObserveJSON("json.omit-trailing", "R.Прочитать(Arg(),);");
ObserveGet("list.get-positive", 0.9, Ложь);
ObserveGet("list.get-negative-fraction", -0.1, Ложь);
ObserveGet("list.get-negative", -1, Ложь);
ObserveGet("list.bracket-negative-fraction", -0.1, Истина);
ObserveGet("list.bracket-positive-fraction", 0.9, Истина);
ObservePicture("list.picture-default", "X.Добавить(1);");
ObservePicture("list.picture-undefined", "X.Добавить(1,,,Неопределено);");
ObservePicture("list.picture-string", "X.Добавить(1,,,""demo"");");
ObserveIteration();
Сообщить("light-native-done");
