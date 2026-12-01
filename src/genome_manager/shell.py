"""Main-window shell for Genome Manager 0.4.1."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


STYLE = """
QMainWindow, QWidget#central {
    background: #f3f6fa;
    color: #243246;
}
QWidget {
    font-family: "Segoe UI", "Noto Sans", sans-serif;
    font-size: 10pt;
}
QLabel#appTitle {
    color: #17283e;
    font-size: 22pt;
    font-weight: 700;
}
QLabel#appSubtitle {
    color: #68778a;
    font-size: 10pt;
}
QLabel#pageTitle {
    color: #17283e;
    font-size: 19pt;
    font-weight: 700;
}
QLabel#sectionTitle {
    color: #25364b;
    font-size: 12pt;
    font-weight: 650;
}
QLabel#cardTitle {
    color: #718096;
    font-size: 9pt;
    font-weight: 600;
}
QLabel#cardValue {
    color: #1d2c40;
    font-size: 16pt;
    font-weight: 700;
}
QFrame#surface, QFrame#metricCard {
    background: #ffffff;
    border: 1px solid #dce4ed;
    border-radius: 10px;
}
QFrame#sidebar {
    background: #ffffff;
    border: 1px solid #dce4ed;
    border-radius: 10px;
}
QFrame#navRow {
    background: transparent;
    border: none;
    border-radius: 7px;
}
QFrame#navRow[selected="true"] {
    background: #e6f0fc;
    border-left: 4px solid #2676c9;
}
QLabel#navLabel {
    color: #526174;
    font-size: 10.5pt;
}
QLabel#navLabel[selected="true"] {
    color: #145da7;
    font-weight: 700;
}
QPushButton#closeButton {
    background: #e6f0fc;
    color: #185fa8;
    border: 1px solid #cfe0f5;
    border-radius: 12px;
    padding: 10px 14px;
    min-height: 28px;
    font-size: 9pt;
    font-weight: 700;
}
QPushButton#closeButton:hover {
    background: #d8e9fa;
}
QPushButton#closeButton:pressed {
    background: #c9dcf1;
}
QComboBox {
    background: #ffffff;
    border: 1px solid #cbd6e2;
    border-radius: 7px;
    padding: 9px 12px;
    min-height: 22px;
    color: #1f2e42;
}
QComboBox::drop-down {
    border: none;
    width: 30px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    selection-background-color: #e6f0fc;
    color: #243246;
    border: 1px solid #cbd6e2;
}
QTableWidget {
    background: #ffffff;
    border: none;
    gridline-color: #edf1f5;
    selection-background-color: #e6f0fc;
    selection-color: #243246;
}
QHeaderView::section {
    background: #f7f9fc;
    color: #68778a;
    border: none;
    border-bottom: 1px solid #dce4ed;
    padding: 10px 8px;
    font-size: 9pt;
    font-weight: 700;
}
QPushButton {
    background: #ffffff;
    color: #2a3a50;
    border: 1px solid #cbd6e2;
    border-radius: 7px;
    padding: 9px 12px;
    min-height: 22px;
}
QPushButton:disabled {
    background: #f5f7fa;
    color: #8995a4;
    border-color: #dce4ed;
}
QProgressBar {
    background: #edf1f5;
    border: none;
    border-radius: 6px;
    min-height: 12px;
    max-height: 12px;
    text-align: center;
}
QProgressBar::chunk {
    background: #2c83c7;
    border-radius: 6px;
}
"""


def _label(text: str, object_name: str | None = None) -> QLabel:
    widget = QLabel(text)
    if object_name:
        widget.setObjectName(object_name)
    return widget


def _metric_card(title: str, value: str) -> QFrame:
    card = QFrame()
    card.setObjectName("metricCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 11, 16, 12)
    layout.setSpacing(3)
    layout.addWidget(_label(title.upper(), "cardTitle"))
    layout.addWidget(_label(value, "cardValue"))
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return card


def _navigation_row(text: str, selected: bool = False) -> QFrame:
    row = QFrame()
    row.setObjectName("navRow")
    row.setProperty("selected", "true" if selected else "false")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(14, 11, 10, 11)
    layout.setSpacing(10)
    mark = _label("●" if selected else "○")
    mark.setStyleSheet("color: #2676c9;" if selected else "color: #9aa6b5;")
    label = _label(text, "navLabel")
    label.setProperty("selected", "true" if selected else "false")
    layout.addWidget(mark)
    layout.addWidget(label, 1)
    return row


class MainWindow(QMainWindow):
    """Visual shell; operational tasks remain inactive. The close button works."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Genome Manager 0.4.1")
        self.setMinimumSize(1180, 760)
        self.setStyleSheet(STYLE)

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        page = QVBoxLayout(central)
        page.setContentsMargins(22, 16, 22, 14)
        page.setSpacing(14)

        page.addWidget(self._build_header())
        page.addLayout(self._build_metrics())

        content = QHBoxLayout()
        content.setSpacing(14)
        content.addWidget(self._build_sidebar())
        content.addWidget(self._build_main_panel(), 1)
        page.addLayout(content, 1)

        footer = QFrame()
        footer.setObjectName("surface")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 8, 12, 8)
        footer_layout.addWidget(_label(
            "Gotowy • Dane biblioteki będą wymieniane z Kombajnem WGS jako osobny pakiet z manifestem."
        ))
        page.addWidget(footer)

    def _build_header(self) -> QWidget:
        header = QWidget()
        layout = QHBoxLayout(header)
        layout.setContentsMargins(2, 0, 2, 0)
        brand = QVBoxLayout()
        brand.setSpacing(2)
        brand.addWidget(_label("Genome Manager", "appTitle"))
        brand.addWidget(_label("Biblioteka genomów WGS • moduł danych", "appSubtitle"))
        layout.addLayout(brand, 1)
        close_button = QPushButton("Zamknij Program")
        close_button.setObjectName("closeButton")
        close_button.setToolTip("Zamknij Genome Manager")
        close_button.clicked.connect(self.close)
        layout.addWidget(close_button)
        return header

    def _build_metrics(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(12)
        for title, value in (
            ("Aktywna kolekcja", "Nie wybrano"),
            ("Rekordy", "—"),
            ("Zweryfikowane", "—"),
            ("Wolne miejsce", "—"),
        ):
            layout.addWidget(_metric_card(title, value), 1)
        return layout

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(210)
        sidebar.setMaximumWidth(260)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(8, 12, 8, 12)
        layout.setSpacing(5)
        for text, selected in (
            ("Pulpit", False),
            ("Biblioteki genomów", True),
            ("Kolejka zadań", False),
            ("Wymiana danych", False),
            ("Raporty", False),
            ("Ustawienia", False),
        ):
            layout.addWidget(_navigation_row(text, selected))
        layout.addStretch(1)
        layout.addWidget(_label("Grupy dalszego rozwoju", "cardTitle"))
        layout.addWidget(_label("Archeony • Protisty • Wektory"))
        return sidebar

    def _build_main_panel(self) -> QWidget:
        scroll_content = QWidget()
        panel_layout = QVBoxLayout(scroll_content)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(12)

        heading = QHBoxLayout()
        title_stack = QVBoxLayout()
        title_stack.setSpacing(2)
        title_stack.addWidget(_label("Biblioteki genomów", "pageTitle"))
        title_stack.addWidget(_label("Lista baz, ich stanów i lokalizacji docelowych.", "appSubtitle"))
        heading.addLayout(title_stack, 1)

        selector = QVBoxLayout()
        selector.setSpacing(4)
        selector.addWidget(_label("GRUPA GENOMÓW", "cardTitle"))
        self.group_selector = QComboBox()
        self.group_selector.addItem("Wirusy", "viruses")
        self.group_selector.addItem("Bakterie — poglądowo", "bacteria")
        self.group_selector.addItem("Grzyby — poglądowo", "fungi")
        self.group_selector.addItem("Human Reference — poglądowo", "human")
        self.group_selector.insertSeparator(self.group_selector.count())
        self.group_selector.addItem("Archeony — rozszerzenie Extended", "archaea")
        self.group_selector.addItem("Protisty — rozszerzenie Extended", "protists")
        self.group_selector.addItem("Wektory — rozszerzenie Extended", "vectors")
        model = self.group_selector.model()
        for index in range(1, self.group_selector.count()):
            if model.item(index) is not None:
                model.item(index).setEnabled(False)
                model.item(index).setForeground(QBrush(QColor("#8b96a5")))
        selector.addWidget(self.group_selector)
        heading.addLayout(selector)
        panel_layout.addLayout(heading)

        list_panel = QFrame()
        list_panel.setObjectName("surface")
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(14, 12, 14, 14)
        list_layout.setSpacing(10)

        list_header = QHBoxLayout()
        list_header.addWidget(_label("Bazy w grupie: Wirusy", "sectionTitle"), 1)
        add_button = QPushButton("Dodaj bazę")
        add_button.setEnabled(False)
        list_header.addWidget(add_button)
        list_layout.addLayout(list_header)

        self.database_table = QTableWidget(1, 5)
        self.database_table.setHorizontalHeaderLabels(
            ["Baza / kolekcja", "Źródło", "Stan", "Rozmiar", "Lokalizacja"]
        )
        self.database_table.verticalHeader().setVisible(False)
        self.database_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.database_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.database_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.database_table.setShowGrid(False)
        self.database_table.setMinimumHeight(155)
        header = self.database_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        row = [
            "Viral Extended (przykład)",
            "NCBI Virus",
            "Poglądowa makieta",
            "—",
            "Nie wybrano katalogu",
        ]
        for column, value in enumerate(row):
            item = QTableWidgetItem(value)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.database_table.setItem(0, column, item)
        self.database_table.setEnabled(False)
        list_layout.addWidget(self.database_table)
        panel_layout.addWidget(list_panel)

        operations = QFrame()
        operations.setObjectName("surface")
        operations_layout = QVBoxLayout(operations)
        operations_layout.setContentsMargins(14, 10, 14, 12)
        operations_layout.setSpacing(8)
        operations_layout.addWidget(_label("Operacje dla wybranej bazy", "sectionTitle"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for index, text in enumerate((
            "Inwentaryzacja",
            "Oszacuj rozmiar",
            "Pobierz dane",
            "Weryfikuj dane",
            "Sprawdź aktualizacje",
            "Generuj raport",
        )):
            button = QPushButton(text)
            button.setEnabled(False)
            grid.addWidget(button, index // 3, index % 3)
        operations_layout.addLayout(grid)
        panel_layout.addWidget(operations)

        progress_panel = QFrame()
        progress_panel.setObjectName("surface")
        progress_layout = QVBoxLayout(progress_panel)
        progress_layout.setContentsMargins(14, 10, 14, 12)
        progress_layout.setSpacing(8)
        progress_header = QHBoxLayout()
        progress_header.addWidget(_label("Postęp zadania", "sectionTitle"), 1)
        progress_header.addWidget(_label("0%"))
        progress_layout.addLayout(progress_header)
        progress = QProgressBar()
        progress.setRange(0, 100)
        progress.setValue(0)
        progress.setTextVisible(False)
        progress_layout.addWidget(progress)

        counters = QHBoxLayout()
        for caption in ("Oczekujące", "Pobrane", "Zweryfikowane", "Błędy / REVIEW"):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            cell.addWidget(_label(caption, "cardTitle"))
            cell.addWidget(_label("—"))
            counters.addLayout(cell, 1)
        progress_layout.addLayout(counters)

        controls = QHBoxLayout()
        for text in ("Wstrzymaj", "Wznów", "Zatrzymaj"):
            button = QPushButton(text)
            button.setEnabled(False)
            controls.addWidget(button)
        progress_layout.addLayout(controls)
        panel_layout.addWidget(progress_panel)

        log = QFrame()
        log.setObjectName("surface")
        log_layout = QHBoxLayout(log)
        log_layout.setContentsMargins(12, 9, 12, 9)
        log_layout.addWidget(_label("›", "sectionTitle"))
        log_layout.addWidget(_label("Dziennik operacji", "sectionTitle"))
        log_layout.addStretch(1)
        log_layout.addWidget(_label("Brak aktywnych zadań", "appSubtitle"))
        panel_layout.addWidget(log)
        panel_layout.addStretch(1)

        from PySide6.QtWidgets import QScrollArea

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(scroll_content)
        scroll.setMinimumWidth(620)
        return scroll

    def _apply_theme(self) -> None:
        self.setStyleSheet(STYLE)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Genome Manager")
    main_font = app.font()
    main_font.setPointSizeF(10.5)
    app.setFont(main_font)

    window = MainWindow()
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
