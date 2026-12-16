# Дата сеанса XML-источника

При создании `SourceApplication(source, session_timezone="Europe/Belgrade")` доступны
`CurrentSessionDate()` и `ТекущаяДатаСеанса()`. Они возвращают текущий момент по
часовому поясу этого сеанса с точностью до секунды. Логические клиент и сервер
одного приложения используют один пояс. Допустимы имена из поставляемой базы IANA;
неизвестный пояс отклоняется при создании приложения.

Для запуска XML-источника из командной строки:

```text
yadinassi --configuration-source ПУТЬ --run-startup --session-timezone Europe/Belgrade
yadinassi --ui --configuration-source ПУТЬ --run-startup --source-workspace --session-timezone Europe/Belgrade
```

В UI тот же параметр доступен для выбранной формы (`--source-form`) и однократной
диагностики. Параметр требует явного `--run-startup` и не меняет пояс процесса.
Без него функция не предоставляется. `CurrentDate()` сохраняет прежнюю политику
часов хоста; региональный код `locale_code` не задаёт пояс.
