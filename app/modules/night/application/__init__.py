"""Application-слой night — публичная граница модуля (R3/R4): 
жизненный цикл отчёта — night, выгрузки — night_export, доставка — night_notify.
Потребители внутри приложения импортируют подмодули напрямую (from
app.modules.night.application.night import …) — по образцу timesheet/notify.
"""
