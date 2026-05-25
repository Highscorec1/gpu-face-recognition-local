import os
import subprocess
from pathlib import Path

import mss
from PySide6.QtCore import Qt, QTimer, QThread, QDate, QUrl, QEvent
from PySide6.QtGui import QPixmap, QDesktopServices, QImage
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QFileDialog, QLineEdit,
    QVBoxLayout, QHBoxLayout, QStackedWidget, QFrame, QCheckBox,
    QDoubleSpinBox, QSpinBox, QTableWidget, QTableWidgetItem, QMessageBox,
    QHeaderView, QFormLayout, QComboBox, QInputDialog, QDateEdit, QDialog,
    QTextEdit, QProgressBar, QSplitter, QScrollArea, QGridLayout, QSizePolicy
)

from app_ui.services.process_runner import ProcessController, python_executable
from app_ui.services.db_service import DatabaseService
from app_ui.services.monitor_worker import IntegratedMonitorWorker
from app_ui.services.recording_worker import RecordingAnalysisWorker
from app_ui.widgets.log_console import LogConsole


class VideoPreview(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("VideoPreview")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(420)
        self.setText("Vista de monitoreo integrada")
        self.setScaledContents(False)


class EventDetailDialog(QDialog):
    def __init__(self, project_root: Path, event_data, parent=None):
        super().__init__(parent)
        self.project_root = project_root
        self.event_data = event_data

        event_id, fecha, usuario, similitud, resultado, imagen = event_data

        self.setWindowTitle(f"Detalle de evento #{event_id}")
        self.resize(760, 620)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel(f"Evento #{event_id}")
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        info = QTextEdit()
        info.setReadOnly(True)
        info.setMaximumHeight(175)

        similitud_txt = "N/A" if similitud is None else f"{float(similitud):.4f}"
        usuario_txt = usuario or "NO_IDENTIFICADO"
        imagen_txt = imagen or "SIN_RUTA"

        info.setText(
            f"Fecha: {fecha}\n"
            f"Usuario: {usuario_txt}\n"
            f"Similitud: {similitud_txt}\n"
            f"Resultado: {resultado}\n"
            f"Imagen / ruta: {imagen_txt}"
        )
        layout.addWidget(info)

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setObjectName("VideoPreview")
        self.image_label.setMinimumHeight(320)
        layout.addWidget(self.image_label, 1)

        self.image_path = self.resolve_image_path(imagen)

        if self.image_path and self.image_path.exists():
            pixmap = QPixmap(str(self.image_path))
            self.image_label.setPixmap(
                pixmap.scaled(720, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:
            self.image_label.setText("No hay imagen disponible para este registro.")

        actions = QHBoxLayout()
        self.btn_open_image = QPushButton("Abrir imagen")
        self.btn_open_folder = QPushButton("Abrir carpeta")
        self.btn_close = QPushButton("Cerrar")

        actions.addWidget(self.btn_open_image)
        actions.addWidget(self.btn_open_folder)
        actions.addStretch()
        actions.addWidget(self.btn_close)

        layout.addLayout(actions)

        self.btn_open_image.clicked.connect(self.open_image)
        self.btn_open_folder.clicked.connect(self.open_folder)
        self.btn_close.clicked.connect(self.accept)

        if not self.image_path or not self.image_path.exists():
            self.btn_open_image.setEnabled(False)
            self.btn_open_folder.setEnabled(False)

    def resolve_image_path(self, imagen):
        if not imagen:
            return None

        p = Path(str(imagen))

        if p.exists():
            return p

        candidate = self.project_root / p

        if candidate.exists():
            return candidate

        return candidate

    def open_image(self):
        if self.image_path and self.image_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.image_path)))

    def open_folder(self):
        if self.image_path and self.image_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.image_path.parent)))


class LoginDialog(QDialog):
    def __init__(self, db: DatabaseService, parent=None):
        super().__init__(parent)
        self.db = db
        self.user = None
        self.setWindowTitle("Ingreso al sistema")
        self.resize(360, 210)
        layout = QVBoxLayout(self)
        title = QLabel("FaceNVR - Login local")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        form = QFormLayout()
        self.input_user = QLineEdit("LOCAL_ADMIN")
        self.input_pin = QLineEdit("")
        self.input_pin.setEchoMode(QLineEdit.Password)
        self.input_pin.setPlaceholderText("PIN inicial: admin123")
        form.addRow("Usuario", self.input_user)
        form.addRow("PIN", self.input_pin)
        layout.addLayout(form)
        self.lbl_hint = QLabel("Roles: ADMIN, OPERADOR, CONSULTA. Cambia el PIN inicial en Ajustes.")
        self.lbl_hint.setObjectName("HelpText")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)
        row = QHBoxLayout()
        self.btn_login = QPushButton("Ingresar")
        self.btn_cancel = QPushButton("Salir")
        self.btn_login.setObjectName("PrimaryButton")
        row.addStretch()
        row.addWidget(self.btn_login)
        row.addWidget(self.btn_cancel)
        layout.addLayout(row)
        self.btn_login.clicked.connect(self.try_login)
        self.btn_cancel.clicked.connect(self.reject)
        self.input_pin.returnPressed.connect(self.try_login)

    def try_login(self):
        user = self.db.authenticate_user(self.input_user.text(), self.input_pin.text())
        if user:
            self.user = user
            self.accept()
            return
        QMessageBox.warning(self, "Acceso negado", "Usuario o PIN incorrecto.")



class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.project_root = Path(__file__).resolve().parents[2]
        self.db = DatabaseService(self.project_root)
        self.db.ensure_schema()
        self.current_user = self.login_required()
        if self.current_user is None:
            QTimer.singleShot(0, QApplication.instance().quit)
            return

        self.task_runner = ProcessController(self.project_root)
        self.task_runner.output.connect(self.on_task_output)
        self.task_runner.finished.connect(self.on_task_finished)

        self.monitor_thread = None
        self.monitor_worker = None
        self.recording_thread = None
        self.recording_worker = None
        self.current_theme = "night"

        self.setWindowTitle("FaceNVR - Consola local")
        self.resize(1380, 840)
        # Tamaño mínimo más flexible para pantallas pequeñas sin romper distribución.
        self.setMinimumSize(980, 640)
        self._compact_mode = False

        self._build_ui()
        self._connect_events()
        self.apply_theme("night")

        self.refresh_monitors()
        self.refresh_grabaciones()
        self.refresh_groups()
        self.refresh_usuarios()
        self.refresh_eventos()
        self.load_runtime_config()
        self.apply_role_permissions()
        self.refresh_system_status()
        self.refresh_auditoria()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_live_data)
        self.timer.start(5000)

    def _build_ui(self):
        container = QWidget()
        main_layout = QHBoxLayout(container)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(72)
        self.sidebar.setMaximumWidth(220)

        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(16, 20, 16, 20)
        sidebar_layout.setSpacing(10)

        title = QLabel("FaceNVR")
        title.setObjectName("AppTitle")
        sidebar_layout.addWidget(title)

        subtitle = QLabel("Consola local")
        subtitle.setObjectName("AppSubtitle")
        sidebar_layout.addWidget(subtitle)
        self.lbl_current_user = QLabel(f"{self.current_user['usuario']} · {self.current_user['rol']}")
        self.lbl_current_user.setObjectName("AppSubtitle")
        sidebar_layout.addWidget(self.lbl_current_user)
        sidebar_layout.addSpacing(14)

        self.btn_monitor = self._nav_button("▣  Monitoreo")
        self.btn_grabaciones = self._nav_button("▣  Grabaciones")
        self.btn_usuarios = self._nav_button("👤  Personas")
        self.btn_eventos = self._nav_button("●  Eventos")
        self.btn_reportes = self._nav_button("▤  Reportes")
        self.btn_config = self._nav_button("⚙  Ajustes")

        # Grabaciones queda debajo de Monitoreo porque es parte directa del flujo operativo.
        self.nav_buttons = [
            self.btn_monitor, self.btn_grabaciones, self.btn_usuarios,
            self.btn_eventos, self.btn_reportes, self.btn_config,
        ]
        self.nav_button_texts = {btn: btn.text() for btn in self.nav_buttons}
        for btn in self.nav_buttons:
            sidebar_layout.addWidget(btn)

        sidebar_layout.addStretch()

        self.btn_theme = QPushButton("Tema fijo: noche")
        self.btn_theme.setObjectName("ThemeButton")
        self.btn_theme.setMinimumHeight(42)
        self.btn_theme.setEnabled(False)
        self.btn_theme.hide()

        self.status_badge = QLabel("● Detenido")
        self.status_badge.setObjectName("StatusBadge")
        self.status_badge.setAlignment(Qt.AlignCenter)
        sidebar_layout.addWidget(self.status_badge)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_monitor())
        self.stack.addWidget(self._page_grabaciones())
        self.stack.addWidget(self._page_usuarios())
        self.stack.addWidget(self._page_eventos())
        self.stack.addWidget(self._page_reportes())
        self.stack.addWidget(self._page_config())

        main_layout.addWidget(self.sidebar)
        main_layout.addWidget(self.stack, 1)
        self.setCentralWidget(container)
        self.set_page(0)

    def _nav_button(self, text):
        btn = QPushButton(text)
        btn.setObjectName("NavButton")
        btn.setCheckable(True)
        btn.setMinimumHeight(44)
        return btn

    def set_page(self, index):
        self.stack.setCurrentIndex(index)
        navs = [self.btn_monitor, self.btn_grabaciones, self.btn_usuarios, self.btn_eventos, self.btn_reportes, self.btn_config]
        for i, btn in enumerate(navs):
            btn.setChecked(i == index)
        if index == 1 and hasattr(self, "table_grabaciones"):
            self.refresh_grabaciones()

    def _page_base(self, title_text):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel(title_text)
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        return page, layout

    def _responsive_scroll_page(self, title_text):
        page, layout = self._page_base(title_text)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content_layout = QGridLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(14)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        return page, content_layout

    def _set_layout_compact(self, compact: bool):
        if getattr(self, "_compact_mode", None) == compact:
            return
        self._compact_mode = compact
        self.sidebar.setMaximumWidth(78 if compact else 220)
        self.sidebar.setMinimumWidth(72 if compact else 180)
        for btn in getattr(self, "nav_buttons", []):
            full = self.nav_button_texts.get(btn, btn.text())
            if compact:
                btn.setText(full.split()[0])
                btn.setToolTip(full)
            else:
                btn.setText(full)
                btn.setToolTip("")
        if hasattr(self, "lbl_current_user"):
            self.lbl_current_user.setVisible(not compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._set_layout_compact(self.width() < 1080)

    def _page_monitor(self):
        page, layout = self._page_base("Monitoreo")

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left_panel = QWidget()
        left = QVBoxLayout(left_panel)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(12)

        right_panel = QWidget()
        right = QVBoxLayout(right_panel)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(12)

        form_box = QFrame()
        form_box.setObjectName("SoftPanel")
        form = QFormLayout(form_box)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(12)

        self.combo_monitor = QComboBox()
        self.btn_refresh_monitors = QPushButton("Detectar")
        monitor_row = QHBoxLayout()
        monitor_row.addWidget(self.combo_monitor, 1)
        monitor_row.addWidget(self.btn_refresh_monitors)

        self.combo_resolucion = QComboBox()
        self.combo_resolucion.addItems(["1280x720", "1600x900", "1920x1080"])

        self.combo_segmentos = QComboBox()
        self.combo_segmentos.addItems(["1 zona", "2 vertical", "2 horizontal", "4 secciones"])
        self.combo_segmentos.setCurrentText("4 secciones")

        self.combo_categoria = QComboBox()
        self.combo_categoria.addItems(["SOSPECHOSOS", "VIP", "TODOS"])

        self.input_codigo = QLineEdit("")
        self.input_codigo.setPlaceholderText("Opcional: P001")

        self.input_nombre = QLineEdit("")
        self.input_nombre.setPlaceholderText("Opcional: nombre exacto")

        self.spin_umbral = QDoubleSpinBox()
        self.spin_umbral.setDecimals(2)
        self.spin_umbral.setRange(0.00, 1.00)
        self.spin_umbral.setSingleStep(0.05)
        self.spin_umbral.setValue(0.35)

        self.spin_procesar = QSpinBox()
        self.spin_procesar.setRange(1, 120)
        self.spin_procesar.setValue(10)

        self.chk_guardar = QCheckBox("Guardar eventos")
        self.chk_guardar.setChecked(True)

        form.addRow("Monitor", monitor_row)
        form.addRow("Resolución", self.combo_resolucion)
        form.addRow("Segmentos", self.combo_segmentos)
        form.addRow("Grupo", self.combo_categoria)
        form.addRow("Código", self.input_codigo)
        form.addRow("Nombre", self.input_nombre)
        form.addRow("Umbral", self.spin_umbral)
        form.addRow("Procesar cada", self.spin_procesar)
        form.addRow("", self.chk_guardar)

        left.addWidget(form_box)

        actions = QHBoxLayout()
        self.btn_start_integrado = QPushButton("Iniciar")
        self.btn_start_integrado.setObjectName("PrimaryButton")
        self.btn_stop_integrado = QPushButton("Detener")
        self.btn_stop_integrado.setObjectName("DangerButton")
        self.btn_clear_log = QPushButton("Limpiar")

        actions.addWidget(self.btn_start_integrado)
        actions.addWidget(self.btn_stop_integrado)
        actions.addWidget(self.btn_clear_log)
        actions.addStretch()
        left.addLayout(actions)

        status_panel = QFrame()
        status_panel.setObjectName("SoftPanel")
        status_layout = QGridLayout(status_panel)
        status_layout.setContentsMargins(14, 12, 14, 12)
        status_layout.setHorizontalSpacing(12)
        status_layout.setVerticalSpacing(6)

        self.lbl_match_count = QLabel("0")
        self.lbl_match_count.setObjectName("MetricNumber")
        self.lbl_last_person = QLabel("Sin coincidencias")
        self.lbl_last_person.setObjectName("MetricText")
        self.lbl_last_group = QLabel("Grupo: -")
        self.lbl_last_group.setObjectName("MetricText")
        self.lbl_validation_count = QLabel("Lecturas: 0/0")
        self.lbl_validation_count.setObjectName("MetricText")

        status_layout.addWidget(QLabel("Coincidencias"), 0, 0)
        status_layout.addWidget(self.lbl_match_count, 1, 0)
        status_layout.addWidget(QLabel("Último objetivo"), 0, 1)
        status_layout.addWidget(self.lbl_last_person, 1, 1)
        status_layout.addWidget(self.lbl_last_group, 2, 1)
        status_layout.addWidget(self.lbl_validation_count, 3, 1)
        status_layout.setColumnStretch(0, 1)
        status_layout.setColumnStretch(1, 3)
        left.addWidget(status_panel)

        self.monitor_log = LogConsole()
        self.monitor_log.write("Panel listo.")
        left.addWidget(self.monitor_log, 1)

        self.video_preview = VideoPreview()
        self.video_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        right.addWidget(self.video_preview, 1)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        return page

    def _page_grabaciones(self):
        page, layout = self._page_base("Grabaciones")

        body = QHBoxLayout()
        body.setSpacing(12)

        panel = QFrame()
        panel.setObjectName("SoftPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 16, 16, 16)
        panel_layout.setSpacing(12)

        info = QLabel("Aquí se listan las grabaciones locales guardadas por el sistema. Coloca o genera los videos únicamente en data/grabaciones.")
        info.setObjectName("HelpText")
        info.setWordWrap(True)
        panel_layout.addWidget(info)

        filtro_box = QFrame()
        filtro_box.setObjectName("SoftPanel")
        filtro_layout = QFormLayout(filtro_box)
        filtro_layout.setContentsMargins(12, 12, 12, 12)
        filtro_layout.setSpacing(8)

        self.combo_grabacion_grupo = QComboBox()
        self.combo_grabacion_persona = QComboBox()
        self.spin_grabacion_umbral = QDoubleSpinBox()
        self.spin_grabacion_umbral.setRange(0.10, 0.95)
        self.spin_grabacion_umbral.setDecimals(2)
        self.spin_grabacion_umbral.setSingleStep(0.01)
        self.spin_grabacion_umbral.setValue(0.35)
        self.spin_grabacion_procesar = QSpinBox()
        self.spin_grabacion_procesar.setRange(1, 120)
        self.spin_grabacion_procesar.setValue(10)
        self.chk_grabacion_guardar = QCheckBox("Guardar captura si hay coincidencia")
        self.chk_grabacion_guardar.setChecked(True)

        filtro_layout.addRow("Grupo a buscar", self.combo_grabacion_grupo)
        filtro_layout.addRow("Persona específica", self.combo_grabacion_persona)
        filtro_layout.addRow("Umbral", self.spin_grabacion_umbral)
        filtro_layout.addRow("Procesar cada N frames", self.spin_grabacion_procesar)
        filtro_layout.addRow("", self.chk_grabacion_guardar)
        panel_layout.addWidget(filtro_box)

        actions = QHBoxLayout()
        self.btn_refresh_grabaciones = QPushButton("Actualizar")
        self.btn_open_grabacion = QPushButton("Abrir video")
        self.btn_open_grabaciones_folder = QPushButton("Abrir carpeta")
        self.btn_analizar_grabacion = QPushButton("Analizar con IA")
        self.btn_analizar_grabacion.setObjectName("PrimaryButton")
        self.btn_stop_grabacion = QPushButton("Detener análisis")
        self.btn_stop_grabacion.setObjectName("DangerButton")
        self.btn_stop_grabacion.setEnabled(False)
        self.btn_open_grabacion.setEnabled(False)
        self.btn_analizar_grabacion.setEnabled(False)
        actions.addWidget(self.btn_refresh_grabaciones)
        actions.addWidget(self.btn_open_grabacion)
        actions.addWidget(self.btn_open_grabaciones_folder)
        actions.addWidget(self.btn_analizar_grabacion)
        actions.addWidget(self.btn_stop_grabacion)
        actions.addStretch()
        panel_layout.addLayout(actions)

        self.progress_grabacion = QProgressBar()
        self.progress_grabacion.setRange(0, 100)
        self.progress_grabacion.setValue(0)
        panel_layout.addWidget(self.progress_grabacion)

        self.table_grabaciones = QTableWidget(0, 5)
        self.table_grabaciones.setHorizontalHeaderLabels(["Archivo", "Fecha modificación", "Tamaño", "Tipo", "Ruta"])
        self.table_grabaciones.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_grabaciones.setAlternatingRowColors(True)
        self.table_grabaciones.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_grabaciones.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_grabaciones.verticalHeader().setVisible(False)
        self.table_grabaciones.setColumnHidden(4, True)
        panel_layout.addWidget(self.table_grabaciones, 1)

        self.grabaciones_log = LogConsole()
        self.grabaciones_log.write("Selecciona una grabación, un grupo y pulsa Analizar con IA.")
        panel_layout.addWidget(self.grabaciones_log, 1)

        preview_panel = QFrame()
        preview_panel.setObjectName("SoftPanel")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(12, 12, 12, 12)
        preview_layout.setSpacing(8)

        preview_title = QLabel("Previsualización")
        preview_title.setObjectName("SectionTitle")
        preview_layout.addWidget(preview_title)

        self.recording_video_preview = VideoPreview()
        self.recording_video_preview.setMinimumHeight(220)
        self.recording_video_preview.setMaximumHeight(320)
        self.recording_video_preview.setText("Selecciona un video para ver una previsualización")
        preview_layout.addWidget(self.recording_video_preview, 0)

        self.lbl_grabacion_preview_info = QLabel("Vista en baja resolución para no cargar recursos.")
        self.lbl_grabacion_preview_info.setObjectName("HelpText")
        self.lbl_grabacion_preview_info.setWordWrap(True)
        preview_layout.addWidget(self.lbl_grabacion_preview_info)
        preview_layout.addStretch(1)

        body.addWidget(panel, 75)
        body.addWidget(preview_panel, 25)
        layout.addLayout(body, 1)
        return page

    def _page_usuarios(self):
        page, layout = self._page_base("Usuarios")

        body = QHBoxLayout()
        left = QVBoxLayout()
        right = QVBoxLayout()

        register_panel = QFrame()
        register_panel.setObjectName("SoftPanel")
        form = QFormLayout(register_panel)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(10)

        self.usuario_nombre = QLineEdit("")
        self.usuario_codigo = QLineEdit("P001")
        self.usuario_grupo = QComboBox()
        self.usuario_observacion = QLineEdit("Registro desde UI")
        self.usuario_imagen = QLineEdit("")
        self.usuario_carpeta = QLineEdit("")

        self.btn_buscar_imagen = QPushButton("Imagen")
        self.btn_buscar_carpeta = QPushButton("Carpeta")

        imagen_row = QHBoxLayout()
        imagen_row.addWidget(self.usuario_imagen, 1)
        imagen_row.addWidget(self.btn_buscar_imagen)

        carpeta_row = QHBoxLayout()
        carpeta_row.addWidget(self.usuario_carpeta, 1)
        carpeta_row.addWidget(self.btn_buscar_carpeta)

        form.addRow("Nombre", self.usuario_nombre)
        form.addRow("Código", self.usuario_codigo)
        form.addRow("Grupo", self.usuario_grupo)
        form.addRow("Observación", self.usuario_observacion)
        form.addRow("Imagen única", imagen_row)
        form.addRow("Carpeta imágenes", carpeta_row)

        register_actions = QHBoxLayout()
        self.btn_registrar_imagen = QPushButton("Registrar imagen")
        self.btn_registrar_imagen.setObjectName("PrimaryButton")
        self.btn_registrar_carpeta = QPushButton("Registrar carpeta")
        self.btn_limpiar_usuario = QPushButton("Limpiar")

        register_actions.addWidget(self.btn_registrar_imagen)
        register_actions.addWidget(self.btn_registrar_carpeta)
        register_actions.addWidget(self.btn_limpiar_usuario)
        register_actions.addStretch()

        form.addRow("", register_actions)
        left.addWidget(register_panel)

        user_actions = QHBoxLayout()

        self.btn_refresh_usuarios = QPushButton("Actualizar")
        self.btn_open_autorizados = QPushButton("Abrir carpeta")
        self.btn_activar_usuario = QPushButton("Activar")
        self.btn_desactivar_usuario = QPushButton("Desactivar")
        self.btn_cambiar_grupo_usuario = QPushButton("Cambiar grupo")
        self.btn_eliminar_embeddings = QPushButton("Eliminar embeddings")
        self.btn_eliminar_usuario = QPushButton("Dar de baja")
        self.btn_eliminar_usuario.setObjectName("DangerButton")
        self.btn_eliminar_usuario_def = QPushButton("Eliminar definitivo")
        self.btn_eliminar_usuario_def.setObjectName("DangerButton")

        for b in [
            self.btn_refresh_usuarios, self.btn_open_autorizados, self.btn_activar_usuario,
            self.btn_desactivar_usuario, self.btn_cambiar_grupo_usuario,
            self.btn_eliminar_embeddings, self.btn_eliminar_usuario, self.btn_eliminar_usuario_def
        ]:
            user_actions.addWidget(b)

        user_actions.addStretch()
        left.addLayout(user_actions)

        self.table_usuarios = QTableWidget(0, 9)
        self.table_usuarios.setHorizontalHeaderLabels([
            "ID", "Nombre", "Código", "Grupo", "Activo", "Observación",
            "Fecha", "Carpeta", "Embeddings"
        ])
        self.table_usuarios.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_usuarios.setAlternatingRowColors(True)
        left.addWidget(self.table_usuarios, 1)

        self.usuarios_log = LogConsole()
        self.usuarios_log.setMaximumHeight(150)
        self.usuarios_log.write("Gestión de usuarios lista.")
        left.addWidget(self.usuarios_log)

        group_panel = QFrame()
        group_panel.setObjectName("SoftPanel")
        group_layout = QVBoxLayout(group_panel)
        group_layout.setContentsMargins(18, 18, 18, 18)
        group_layout.setSpacing(10)

        group_title = QLabel("Grupos")
        group_title.setObjectName("SectionTitle")
        group_layout.addWidget(group_title)

        group_form = QFormLayout()
        self.grupo_nombre = QLineEdit("")
        self.grupo_nombre.setPlaceholderText("Ejemplo: EMPLEADOS")
        self.grupo_descripcion = QLineEdit("")
        self.grupo_descripcion.setPlaceholderText("Descripción opcional")

        group_form.addRow("Nombre", self.grupo_nombre)
        group_form.addRow("Descripción", self.grupo_descripcion)
        group_layout.addLayout(group_form)

        group_actions = QHBoxLayout()
        self.btn_crear_grupo = QPushButton("Crear grupo")
        self.btn_crear_grupo.setObjectName("PrimaryButton")
        self.btn_eliminar_grupo = QPushButton("Eliminar grupo")
        self.btn_eliminar_grupo.setObjectName("DangerButton")
        self.btn_refresh_grupos = QPushButton("Actualizar")

        group_actions.addWidget(self.btn_crear_grupo)
        group_actions.addWidget(self.btn_eliminar_grupo)
        group_actions.addWidget(self.btn_refresh_grupos)
        group_layout.addLayout(group_actions)

        self.table_grupos = QTableWidget(0, 5)
        self.table_grupos.setHorizontalHeaderLabels([
            "ID", "Nombre", "Descripción", "Activo", "Fecha"
        ])
        self.table_grupos.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_grupos.setAlternatingRowColors(True)
        group_layout.addWidget(self.table_grupos, 1)

        right.addWidget(group_panel)

        body.addLayout(left, 68)
        body.addLayout(right, 32)
        layout.addLayout(body, 1)

        return page

    def _page_eventos(self):
        page, layout = self._page_base("Eventos")

        filter_panel = QFrame()
        filter_panel.setObjectName("SoftPanel")
        filter_layout = QHBoxLayout(filter_panel)
        filter_layout.setContentsMargins(16, 14, 16, 14)
        filter_layout.setSpacing(10)

        self.event_fecha_desde = QDateEdit()
        self.event_fecha_desde.setCalendarPopup(True)
        self.event_fecha_desde.setDisplayFormat("yyyy-MM-dd")
        self.event_fecha_desde.setDate(QDate.currentDate().addMonths(-1))

        self.event_fecha_hasta = QDateEdit()
        self.event_fecha_hasta.setCalendarPopup(True)
        self.event_fecha_hasta.setDisplayFormat("yyyy-MM-dd")
        self.event_fecha_hasta.setDate(QDate.currentDate())

        self.event_usuario = QLineEdit("")
        self.event_usuario.setPlaceholderText("Usuario")

        self.event_resultado = QLineEdit("")
        self.event_resultado.setPlaceholderText("Resultado / zona")

        self.event_estado_revision = QComboBox()
        self.event_estado_revision.addItems(["TODOS", "PENDIENTE", "CONFIRMADO", "FALSO_POSITIVO", "DESCARTADO"])

        self.event_ordenar_por = QComboBox()
        self.event_ordenar_por.addItems(["fecha", "id", "usuario", "similitud", "resultado"])

        self.event_orden = QComboBox()
        self.event_orden.addItems(["DESC", "ASC"])

        self.event_limite = QSpinBox()
        self.event_limite.setRange(10, 5000)
        self.event_limite.setValue(300)

        self.btn_aplicar_filtros = QPushButton("Filtrar")
        self.btn_limpiar_filtros = QPushButton("Limpiar")
        self.btn_refresh_eventos = QPushButton("Actualizar")
        self.chk_auto_refresh_eventos = QCheckBox("Auto actualizar")
        self.chk_auto_refresh_eventos.setToolTip("Si está apagado, la lista no se recarga sola ni se mueve mientras la revisas.")
        self.btn_export_eventos = QPushButton("Exportar CSV")
        self.btn_open_event_folder = QPushButton("Abrir capturas")
        self.btn_event_confirmar = QPushButton("Confirmar")
        self.btn_event_falso = QPushButton("Falso positivo")
        self.btn_event_descartar = QPushButton("Descartar")

        filter_layout.addWidget(QLabel("Desde"))
        filter_layout.addWidget(self.event_fecha_desde)
        filter_layout.addWidget(QLabel("Hasta"))
        filter_layout.addWidget(self.event_fecha_hasta)
        filter_layout.addWidget(self.event_usuario)
        filter_layout.addWidget(self.event_resultado)
        filter_layout.addWidget(QLabel("Estado"))
        filter_layout.addWidget(self.event_estado_revision)
        filter_layout.addWidget(QLabel("Ordenar"))
        filter_layout.addWidget(self.event_ordenar_por)
        filter_layout.addWidget(self.event_orden)
        filter_layout.addWidget(QLabel("Límite"))
        filter_layout.addWidget(self.event_limite)
        filter_layout.addWidget(self.btn_aplicar_filtros)
        filter_layout.addWidget(self.btn_limpiar_filtros)

        layout.addWidget(filter_panel)

        actions = QHBoxLayout()
        actions.addWidget(self.btn_refresh_eventos)
        actions.addWidget(self.chk_auto_refresh_eventos)
        actions.addWidget(self.btn_export_eventos)
        actions.addWidget(self.btn_open_event_folder)
        actions.addWidget(self.btn_event_confirmar)
        actions.addWidget(self.btn_event_falso)
        actions.addWidget(self.btn_event_descartar)
        actions.addStretch()
        layout.addLayout(actions)

        self.table_eventos = QTableWidget(0, 7)
        self.table_eventos.setHorizontalHeaderLabels([
            "ID", "Fecha", "Usuario", "Similitud", "Resultado", "Estado", "Ruta"
        ])
        self.table_eventos.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_eventos.setAlternatingRowColors(True)
        self.table_eventos.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_eventos.setEditTriggers(QTableWidget.NoEditTriggers)
        # Se desactiva el ordenamiento interno para evitar que Qt reordene la tabla
        # mientras se cargan/actualizan datos. El orden oficial se controla con
        # los combos "Ordenar" y "ASC/DESC" desde la consulta SQL.
        self.table_eventos.setSortingEnabled(False)
        self.table_eventos.verticalHeader().setVisible(False)
        self.table_eventos.setColumnHidden(6, True)

        self.event_preview_panel = QFrame()
        self.event_preview_panel.setObjectName("SoftPanel")
        preview_layout = QVBoxLayout(self.event_preview_panel)
        preview_layout.setContentsMargins(16, 16, 16, 16)
        preview_layout.setSpacing(10)

        preview_title = QLabel("Vista rápida")
        preview_title.setObjectName("SectionTitle")
        preview_layout.addWidget(preview_title)

        self.event_preview_image = QLabel("Selecciona un evento")
        self.event_preview_image.setObjectName("EventPreviewImage")
        self.event_preview_image.setAlignment(Qt.AlignCenter)
        self.event_preview_image.setMinimumHeight(230)
        preview_layout.addWidget(self.event_preview_image)

        self.event_preview_info = QTextEdit()
        self.event_preview_info.setReadOnly(True)
        self.event_preview_info.setMaximumHeight(160)
        self.event_preview_info.setText("Sin selección.")
        preview_layout.addWidget(self.event_preview_info)

        self.btn_preview_open = QPushButton("Abrir imagen")
        self.btn_preview_open.setEnabled(False)
        preview_layout.addWidget(self.btn_preview_open)
        preview_layout.addStretch()

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self.table_eventos, 74)
        body.addWidget(self.event_preview_panel, 26)
        layout.addLayout(body, 1)

        hint = QLabel("Selecciona un evento para ver el resumen. Doble clic para abrir el detalle completo.")
        hint.setObjectName("HelpText")
        layout.addWidget(hint)

        return page

    def _page_reportes(self):
        page, layout = self._page_base("Reportes")

        actions = QHBoxLayout()
        self.btn_export_report = QPushButton("Exportar CSV")
        self.btn_generate_thesis_report = QPushButton("Generar reporte tesis")
        self.btn_generate_thesis_report.setObjectName("PrimaryButton")
        self.btn_open_reports = QPushButton("Abrir reportes")

        actions.addWidget(self.btn_export_report)
        actions.addWidget(self.btn_generate_thesis_report)
        actions.addWidget(self.btn_open_reports)
        actions.addStretch()

        layout.addLayout(actions)

        self.report_log = LogConsole()
        self.report_log.write("Listo para exportar.")
        layout.addWidget(self.report_log, 1)

        return page

    def _page_config(self):
        page, grid = self._responsive_scroll_page("Configuración")

        paths_panel = QFrame()
        paths_panel.setObjectName("SoftPanel")
        paths_form = QFormLayout(paths_panel)
        paths_form.setContentsMargins(18, 18, 18, 18)
        paths_form.setSpacing(10)

        self.lbl_project_root = QLabel(str(self.project_root))
        self.lbl_db_path = QLabel(str(self.project_root / "data" / "database" / "rostros.db"))
        self.lbl_events_path = QLabel(str(self.project_root / "resultados" / "eventos"))
        self.lbl_recordings_path = QLabel(str(self.project_root / "data" / "grabaciones"))
        self.lbl_reports_path = QLabel(str(self.project_root / "resultados" / "reportes"))

        for lbl in [self.lbl_project_root, self.lbl_db_path, self.lbl_events_path, self.lbl_recordings_path, self.lbl_reports_path]:
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setWordWrap(True)
            lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        paths_form.addRow("Proyecto", self.lbl_project_root)
        paths_form.addRow("Base de datos", self.lbl_db_path)
        paths_form.addRow("Capturas", self.lbl_events_path)
        paths_form.addRow("Grabaciones", self.lbl_recordings_path)
        paths_form.addRow("Reportes", self.lbl_reports_path)

        runtime_panel = QFrame()
        runtime_panel.setObjectName("SoftPanel")
        runtime_form = QFormLayout(runtime_panel)
        runtime_form.setContentsMargins(18, 18, 18, 18)
        runtime_form.setSpacing(10)

        self.retention_days = QSpinBox()
        self.retention_days.setRange(1, 3650)
        self.retention_days.setValue(90)
        self.recording_retention_days = QSpinBox()
        self.recording_retention_days.setRange(1, 3650)
        self.recording_retention_days.setValue(180)
        self.cfg_umbral_sospechosos = QDoubleSpinBox()
        self.cfg_umbral_sospechosos.setRange(0.10, 0.95)
        self.cfg_umbral_sospechosos.setDecimals(2)
        self.cfg_umbral_sospechosos.setSingleStep(0.01)
        self.cfg_umbral_vip = QDoubleSpinBox()
        self.cfg_umbral_vip.setRange(0.10, 0.95)
        self.cfg_umbral_vip.setDecimals(2)
        self.cfg_umbral_vip.setSingleStep(0.01)
        self.cfg_frames_positivos = QSpinBox()
        self.cfg_frames_positivos.setRange(1, 20)
        self.cfg_lecturas_requeridas = QSpinBox()
        self.cfg_lecturas_requeridas.setRange(1, 30)
        self.cfg_cooldown_alerta = QSpinBox()
        self.cfg_cooldown_alerta.setRange(1, 3600)
        self.cfg_ahorro_minimizar = QCheckBox("Activar ahorro al minimizar")
        self.btn_save_config = QPushButton("Guardar configuración")
        self.btn_save_config.setObjectName("PrimaryButton")

        runtime_form.addRow("Retención eventos/días", self.retention_days)
        runtime_form.addRow("Retención grabaciones/días", self.recording_retention_days)
        runtime_form.addRow("Umbral sospechosos", self.cfg_umbral_sospechosos)
        runtime_form.addRow("Umbral VIP", self.cfg_umbral_vip)
        runtime_form.addRow("Frames positivos", self.cfg_frames_positivos)
        runtime_form.addRow("Lecturas requeridas", self.cfg_lecturas_requeridas)
        runtime_form.addRow("Cooldown alerta/seg", self.cfg_cooldown_alerta)
        runtime_form.addRow("Ahorro recursos", self.cfg_ahorro_minimizar)
        runtime_form.addRow("", self.btn_save_config)

        users_panel = QFrame()
        users_panel.setObjectName("SoftPanel")
        users_form = QFormLayout(users_panel)
        users_form.setContentsMargins(18, 18, 18, 18)
        users_form.setSpacing(10)

        user_admin_actions = QGridLayout()
        self.input_new_system_user = QLineEdit("")
        self.input_new_system_user.setPlaceholderText("Nuevo usuario")
        self.combo_new_system_role = QComboBox()
        self.combo_new_system_role.addItems(["OPERADOR", "CONSULTA", "ADMIN"])
        self.input_new_system_pin = QLineEdit("")
        self.input_new_system_pin.setPlaceholderText("PIN")
        self.input_new_system_pin.setEchoMode(QLineEdit.Password)
        self.btn_create_system_user = QPushButton("Crear usuario sistema")
        user_admin_actions.addWidget(self.input_new_system_user, 0, 0)
        user_admin_actions.addWidget(self.combo_new_system_role, 0, 1)
        user_admin_actions.addWidget(self.input_new_system_pin, 1, 0)
        user_admin_actions.addWidget(self.btn_create_system_user, 1, 1)
        user_admin_actions.setColumnStretch(0, 2)
        user_admin_actions.setColumnStretch(1, 1)
        users_form.addRow("Usuarios sistema", user_admin_actions)

        pin_actions = QHBoxLayout()
        self.input_change_pin = QLineEdit("")
        self.input_change_pin.setPlaceholderText("Nuevo PIN usuario actual")
        self.input_change_pin.setEchoMode(QLineEdit.Password)
        self.btn_change_my_pin = QPushButton("Cambiar mi PIN")
        pin_actions.addWidget(self.input_change_pin, 1)
        pin_actions.addWidget(self.btn_change_my_pin)
        users_form.addRow("Mi PIN", pin_actions)

        actions_panel = QFrame()
        actions_panel.setObjectName("SoftPanel")
        actions_layout = QGridLayout(actions_panel)
        actions_layout.setContentsMargins(18, 18, 18, 18)
        actions_layout.setSpacing(10)
        self.btn_backup_db = QPushButton("Respaldar BD")
        self.btn_cleanup_events = QPushButton("Limpiar eventos antiguos")
        self.btn_cleanup_recordings = QPushButton("Limpiar grabaciones antiguas")
        self.btn_refresh_status = QPushButton("Actualizar estado")
        for i, btn in enumerate([self.btn_backup_db, self.btn_cleanup_events, self.btn_cleanup_recordings, self.btn_refresh_status]):
            actions_layout.addWidget(btn, i // 2, i % 2)
        actions_layout.setColumnStretch(0, 1)
        actions_layout.setColumnStretch(1, 1)

        status_panel = QFrame()
        status_panel.setObjectName("SoftPanel")
        status_layout = QVBoxLayout(status_panel)
        status_layout.setContentsMargins(18, 18, 18, 18)
        title_status = QLabel("Estado del sistema")
        title_status.setObjectName("SectionTitle")
        status_layout.addWidget(title_status)
        self.system_status = QTextEdit()
        self.system_status.setReadOnly(True)
        self.system_status.setMinimumHeight(150)
        status_layout.addWidget(self.system_status)

        audit_panel = QFrame()
        audit_panel.setObjectName("SoftPanel")
        audit_layout = QVBoxLayout(audit_panel)
        audit_layout.setContentsMargins(18, 18, 18, 18)
        audit_title = QLabel("Auditoría de acciones")
        audit_title.setObjectName("SectionTitle")
        audit_layout.addWidget(audit_title)
        self.table_auditoria = QTableWidget(0, 7)
        self.table_auditoria.setHorizontalHeaderLabels(["ID", "Fecha", "Usuario", "Acción", "Entidad", "Entidad ID", "Detalle"])
        self.table_auditoria.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_auditoria.setAlternatingRowColors(True)
        self.table_auditoria.setEditTriggers(QTableWidget.NoEditTriggers)
        audit_layout.addWidget(self.table_auditoria, 1)

        grid.addWidget(paths_panel, 0, 0)
        grid.addWidget(runtime_panel, 0, 1)
        grid.addWidget(users_panel, 1, 0)
        grid.addWidget(actions_panel, 1, 1)
        grid.addWidget(status_panel, 2, 0, 1, 2)
        grid.addWidget(audit_panel, 3, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(3, 1)

        return page

    def _connect_events(self):
        self.btn_monitor.clicked.connect(lambda: self.set_page(0))
        self.btn_grabaciones.clicked.connect(lambda: self.set_page(1))
        self.btn_usuarios.clicked.connect(lambda: self.set_page(2))
        self.btn_eventos.clicked.connect(lambda: self.set_page(3))
        self.btn_reportes.clicked.connect(lambda: self.set_page(4))
        self.btn_config.clicked.connect(lambda: self.set_page(5))

        self.btn_refresh_monitors.clicked.connect(self.refresh_monitors)
        self.btn_start_integrado.clicked.connect(self.start_integrated_monitor)
        self.btn_refresh_grabaciones.clicked.connect(self.refresh_grabaciones)
        self.btn_open_grabacion.clicked.connect(self.open_selected_grabacion)
        self.btn_open_grabaciones_folder.clicked.connect(self.open_recordings_folder)
        self.btn_analizar_grabacion.clicked.connect(self.start_recording_analysis)
        self.btn_stop_grabacion.clicked.connect(self.stop_recording_analysis)
        self.combo_grabacion_grupo.currentTextChanged.connect(self.refresh_grabacion_personas)
        self.combo_grabacion_grupo.currentTextChanged.connect(self.apply_group_threshold_to_recording)
        self.table_grabaciones.itemSelectionChanged.connect(self.on_grabacion_selection_changed)
        self.table_grabaciones.cellDoubleClicked.connect(lambda *_: self.open_selected_grabacion())
        self.btn_stop_integrado.clicked.connect(self.stop_integrated_monitor)
        self.btn_clear_log.clicked.connect(self.monitor_log.clear_log)
        self.combo_categoria.currentTextChanged.connect(self.apply_group_threshold_to_monitor)

        self.btn_buscar_imagen.clicked.connect(self.select_user_image)
        self.btn_buscar_carpeta.clicked.connect(self.select_user_folder)
        self.btn_registrar_imagen.clicked.connect(self.register_user_image)
        self.btn_registrar_carpeta.clicked.connect(self.register_user_folder)
        self.btn_limpiar_usuario.clicked.connect(self.clear_user_form)

        self.btn_refresh_usuarios.clicked.connect(self.refresh_usuarios)
        self.btn_open_autorizados.clicked.connect(lambda: self.open_folder(self.project_root / "data" / "rostros_autorizados"))
        self.btn_activar_usuario.clicked.connect(lambda: self.set_selected_user_active(True))
        self.btn_desactivar_usuario.clicked.connect(lambda: self.set_selected_user_active(False))
        self.btn_cambiar_grupo_usuario.clicked.connect(self.change_selected_user_group)
        self.btn_eliminar_embeddings.clicked.connect(self.delete_selected_user_embeddings)
        self.btn_eliminar_usuario.clicked.connect(self.delete_selected_user)
        self.btn_eliminar_usuario_def.clicked.connect(self.delete_selected_user_definitive)

        self.btn_crear_grupo.clicked.connect(self.create_group)
        self.btn_eliminar_grupo.clicked.connect(self.delete_selected_group)
        self.btn_refresh_grupos.clicked.connect(self.refresh_groups)

        self.btn_aplicar_filtros.clicked.connect(self.refresh_eventos)
        self.btn_limpiar_filtros.clicked.connect(self.clear_event_filters)
        self.btn_refresh_eventos.clicked.connect(self.refresh_eventos)
        self.btn_export_eventos.clicked.connect(self.export_csv)
        self.btn_open_event_folder.clicked.connect(lambda: self.open_folder(self.project_root / "resultados" / "eventos"))
        self.btn_event_confirmar.clicked.connect(lambda: self.set_selected_event_status("CONFIRMADO"))
        self.btn_event_falso.clicked.connect(lambda: self.set_selected_event_status("FALSO_POSITIVO"))
        self.btn_event_descartar.clicked.connect(lambda: self.set_selected_event_status("DESCARTADO"))
        self.table_eventos.cellDoubleClicked.connect(self.show_event_detail)
        self.table_eventos.itemSelectionChanged.connect(self.update_event_preview)
        self.btn_preview_open.clicked.connect(self.open_selected_event_image)

        self.btn_export_report.clicked.connect(self.export_csv)
        self.btn_generate_thesis_report.clicked.connect(self.generate_thesis_report)
        self.btn_open_reports.clicked.connect(lambda: self.open_folder(self.project_root / "resultados" / "reportes"))
        self.btn_backup_db.clicked.connect(self.backup_database)
        self.btn_cleanup_events.clicked.connect(self.cleanup_old_events)
        self.btn_cleanup_recordings.clicked.connect(self.cleanup_old_recordings)
        self.btn_save_config.clicked.connect(self.save_runtime_config)
        self.btn_create_system_user.clicked.connect(self.create_system_user_from_ui)
        self.btn_change_my_pin.clicked.connect(self.change_my_pin)
        self.btn_refresh_status.clicked.connect(lambda: (self.refresh_system_status(), self.refresh_auditoria()))

    def login_required(self):
        dlg = LoginDialog(self.db)
        if dlg.exec() == QDialog.Accepted:
            return dlg.user
        return None

    def current_role(self):
        return (self.current_user or {}).get("rol", "CONSULTA").upper()

    def is_admin(self):
        return self.current_role() == "ADMIN"

    def is_operator_or_admin(self):
        return self.current_role() in {"ADMIN", "OPERADOR"}

    def apply_role_permissions(self):
        # CONSULTA solo revisa eventos/reportes; OPERADOR monitorea; ADMIN administra datos sensibles.
        admin_widgets = [
            getattr(self, "btn_registrar_imagen", None), getattr(self, "btn_registrar_carpeta", None),
            getattr(self, "btn_eliminar_usuario", None), getattr(self, "btn_eliminar_usuario_def", None),
            getattr(self, "btn_eliminar_embeddings", None), getattr(self, "btn_cambiar_grupo_usuario", None),
            getattr(self, "btn_crear_grupo", None), getattr(self, "btn_eliminar_grupo", None),
            getattr(self, "btn_backup_db", None), getattr(self, "btn_cleanup_events", None),
            getattr(self, "btn_cleanup_recordings", None), getattr(self, "btn_save_config", None),
            getattr(self, "btn_create_system_user", None),
        ]
        operator_widgets = [
            getattr(self, "btn_start_integrado", None), getattr(self, "btn_analizar_grabacion", None),
            getattr(self, "btn_stop_integrado", None), getattr(self, "btn_stop_grabacion", None),
        ]
        for w in admin_widgets:
            if w:
                w.setEnabled(self.is_admin())
        for w in operator_widgets:
            if w:
                w.setEnabled(self.is_operator_or_admin())

    def load_runtime_config(self):
        cfg = self.db.get_config()
        def f(key, default):
            try: return float(cfg.get(key, default))
            except Exception: return float(default)
        def i(key, default):
            try: return int(float(cfg.get(key, default)))
            except Exception: return int(default)
        self.retention_days.setValue(i("retention_days", 90))
        self.recording_retention_days.setValue(i("recording_retention_days", 180))
        self.cfg_umbral_sospechosos.setValue(f("umbral_sospechosos", 0.35))
        self.cfg_umbral_vip.setValue(f("umbral_vip", 0.35))
        self.cfg_frames_positivos.setValue(i("frames_positivos", 3))
        self.cfg_lecturas_requeridas.setValue(i("lecturas_requeridas", 5))
        self.cfg_cooldown_alerta.setValue(i("cooldown_alerta", 30))
        self.cfg_ahorro_minimizar.setChecked(str(cfg.get("modo_ahorro_minimizar", "1")) == "1")
        # Aplica umbral inicial según grupo seleccionado.
        self.apply_group_threshold_to_monitor()
        self.apply_group_threshold_to_recording()

    def save_runtime_config(self):
        if not self.is_admin():
            QMessageBox.warning(self, "Permiso", "Solo ADMIN puede cambiar la configuración.")
            return
        data = {
            "retention_days": self.retention_days.value(),
            "recording_retention_days": self.recording_retention_days.value(),
            "umbral_sospechosos": self.cfg_umbral_sospechosos.value(),
            "umbral_vip": self.cfg_umbral_vip.value(),
            "frames_positivos": self.cfg_frames_positivos.value(),
            "lecturas_requeridas": self.cfg_lecturas_requeridas.value(),
            "cooldown_alerta": self.cfg_cooldown_alerta.value(),
            "modo_ahorro_minimizar": 1 if self.cfg_ahorro_minimizar.isChecked() else 0,
        }
        self.db.set_many_config(data)
        QMessageBox.information(self, "Configuración", "Configuración guardada.")
        self.refresh_system_status()
        self.refresh_auditoria()

    def apply_group_threshold_to_monitor(self):
        grupo = self.combo_categoria.currentText().upper() if hasattr(self, "combo_categoria") else "SOSPECHOSOS"
        if grupo == "VIP":
            self.spin_umbral.setValue(self.cfg_umbral_vip.value())
        elif grupo == "SOSPECHOSOS":
            self.spin_umbral.setValue(self.cfg_umbral_sospechosos.value())

    def apply_group_threshold_to_recording(self):
        grupo = self.combo_grabacion_grupo.currentText().upper() if hasattr(self, "combo_grabacion_grupo") else "SOSPECHOSOS"
        if grupo == "VIP":
            self.spin_grabacion_umbral.setValue(self.cfg_umbral_vip.value())
        elif grupo == "SOSPECHOSOS":
            self.spin_grabacion_umbral.setValue(self.cfg_umbral_sospechosos.value())

    def create_system_user_from_ui(self):
        if not self.is_admin():
            QMessageBox.warning(self, "Permiso", "Solo ADMIN puede crear usuarios de sistema.")
            return
        usuario = self.input_new_system_user.text().strip()
        pin = self.input_new_system_pin.text().strip()
        if not usuario or not pin:
            QMessageBox.information(self, "Usuarios", "Ingresa usuario y PIN.")
            return
        try:
            self.db.create_system_user(usuario, self.combo_new_system_role.currentText(), pin)
            self.input_new_system_user.clear(); self.input_new_system_pin.clear()
            QMessageBox.information(self, "Usuarios", "Usuario de sistema creado.")
            self.refresh_system_status(); self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def change_my_pin(self):
        pin = self.input_change_pin.text().strip()
        if len(pin) < 4:
            QMessageBox.information(self, "PIN", "Usa un PIN de al menos 4 caracteres.")
            return
        try:
            self.db.set_system_user_pin(self.current_user["usuario"], pin)
            self.input_change_pin.clear()
            QMessageBox.information(self, "PIN", "PIN actualizado.")
            self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def apply_theme(self, theme_name="night"):
        # Tema único de operación: noche simple, bajo contraste agresivo y sin colores innecesarios.
        self.current_theme = "night"
        qss_path = self.project_root / "app_ui" / "styles" / "night.qss"
        if qss_path.exists():
            self.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    def toggle_theme(self):
        self.apply_theme("night")

    def recordings_dirs(self):
        # Carpeta única oficial para grabaciones del sistema.
        return [self.project_root / "data" / "grabaciones"]

    def ensure_recordings_dirs(self):
        for folder in self.recordings_dirs():
            folder.mkdir(parents=True, exist_ok=True)

    def refresh_grabaciones(self):
        if not hasattr(self, "table_grabaciones"):
            return
        self.ensure_recordings_dirs()
        video_exts = {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".webm"}
        files = []
        for folder in self.recordings_dirs():
            if not folder.exists():
                continue
            for item in folder.rglob("*"):
                if item.is_file() and item.suffix.lower() in video_exts:
                    files.append(item)
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)

        self.table_grabaciones.setRowCount(0)
        from datetime import datetime
        for row, file_path in enumerate(files):
            st = file_path.stat()
            size_mb = st.st_size / (1024 * 1024)
            fecha = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            rel = str(file_path.relative_to(self.project_root)) if file_path.is_relative_to(self.project_root) else str(file_path)
            values = [file_path.name, fecha, f"{size_mb:.2f} MB", file_path.suffix.lower().replace('.', '').upper(), rel]
            self.table_grabaciones.insertRow(row)
            for col, value in enumerate(values):
                self.table_grabaciones.setItem(row, col, QTableWidgetItem(value))
        self.update_grabacion_actions()

    def selected_grabacion_path(self):
        if not hasattr(self, "table_grabaciones"):
            return None
        row = self.table_grabaciones.currentRow()
        if row < 0:
            return None
        item = self.table_grabaciones.item(row, 4)
        if not item:
            return None
        p = Path(item.text())
        if not p.is_absolute():
            p = self.project_root / p
        return p

    def update_grabacion_actions(self):
        path = self.selected_grabacion_path()
        available = bool(path and path.exists())
        self.btn_open_grabacion.setEnabled(available)
        self.btn_analizar_grabacion.setEnabled(available and not self.recording_thread)

    def on_grabacion_selection_changed(self):
        self.update_grabacion_actions()
        self.update_recording_preview_from_selection()

    def update_recording_preview_from_selection(self):
        path = self.selected_grabacion_path()
        if not hasattr(self, "recording_video_preview"):
            return
        if not path or not path.exists():
            self.recording_video_preview.clear()
            self.recording_video_preview.setText("Selecciona un video para ver una previsualización")
            if hasattr(self, "lbl_grabacion_preview_info"):
                self.lbl_grabacion_preview_info.setText("Vista en baja resolución para no cargar recursos.")
            return
        self.load_recording_preview_frame(path)

    def load_recording_preview_frame(self, path: Path):
        try:
            import cv2
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                self.recording_video_preview.clear()
                self.recording_video_preview.setText("No se pudo abrir la previsualización del video")
                return

            # Saltamos unos frames para evitar portadas negras en algunos videos.
            frame = None
            for _ in range(8):
                ok, candidate = cap.read()
                if not ok:
                    break
                frame = candidate
            cap.release()

            if frame is None:
                self.recording_video_preview.clear()
                self.recording_video_preview.setText("No se pudo leer un frame del video")
                return

            h, w = frame.shape[:2]
            max_w = 360
            if w > max_w:
                scale = max_w / float(w)
                frame = cv2.resize(frame, (max_w, max(1, int(h * scale))))

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            qimg = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
            self.update_recording_video_frame(qimg)

            if hasattr(self, "lbl_grabacion_preview_info"):
                size_mb = path.stat().st_size / (1024 * 1024)
                self.lbl_grabacion_preview_info.setText(
                    f"{path.name}\nTamaño: {size_mb:.2f} MB\nPrevisualización reducida."
                )
        except Exception as exc:
            self.recording_video_preview.clear()
            self.recording_video_preview.setText("Error al generar previsualización")
            if hasattr(self, "grabaciones_log"):
                self.grabaciones_log.write(f"No se pudo previsualizar el video: {exc}")

    def open_selected_grabacion(self):
        path = self.selected_grabacion_path()
        if path and path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.information(self, "Grabaciones", "Selecciona una grabación válida.")

    def open_recordings_folder(self):
        self.ensure_recordings_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project_root / "data" / "grabaciones")))

    def refresh_grabacion_personas(self):
        if not hasattr(self, "combo_grabacion_persona"):
            return
        grupo = self.combo_grabacion_grupo.currentText() if self.combo_grabacion_grupo.count() else "TODOS"
        current = self.combo_grabacion_persona.currentData()
        self.combo_grabacion_persona.blockSignals(True)
        self.combo_grabacion_persona.clear()
        self.combo_grabacion_persona.addItem("Todas las personas del grupo", None)
        try:
            for persona_id, nombre, codigo, grupo_nombre in self.db.get_personas_for_group(grupo):
                label = f"{nombre}"
                if codigo:
                    label += f" ({codigo})"
                self.combo_grabacion_persona.addItem(label, {"id": persona_id, "nombre": nombre, "codigo": codigo, "grupo": grupo_nombre})
        except Exception as exc:
            self.grabaciones_log.write(f"No se pudo cargar personas del grupo: {exc}")
        if current:
            for i in range(self.combo_grabacion_persona.count()):
                data = self.combo_grabacion_persona.itemData(i)
                if data and data.get("id") == current.get("id"):
                    self.combo_grabacion_persona.setCurrentIndex(i)
                    break
        self.combo_grabacion_persona.blockSignals(False)

    def start_recording_analysis(self):
        if not self.is_operator_or_admin():
            QMessageBox.warning(self, "Permiso", "Tu rol no permite analizar grabaciones.")
            return
        if self.recording_thread and self.recording_thread.isRunning():
            QMessageBox.warning(self, "Grabaciones", "Ya hay un análisis de grabación en ejecución.")
            return
        video_path = self.selected_grabacion_path()
        if not video_path or not video_path.exists():
            QMessageBox.information(self, "Grabaciones", "Selecciona una grabación válida.")
            return

        persona = self.combo_grabacion_persona.currentData()
        codigo = persona.get("codigo") if persona else None
        nombre = persona.get("nombre") if persona else None
        grupo = self.combo_grabacion_grupo.currentText() or "TODOS"

        self.recording_thread = QThread()
        self.recording_worker = RecordingAnalysisWorker(
            project_root=self.project_root,
            video_path=video_path,
            categoria=grupo,
            codigo_objetivo=codigo,
            nombre_objetivo=nombre,
            umbral=float(self.spin_grabacion_umbral.value()),
            procesar_cada=int(self.spin_grabacion_procesar.value()),
            guardar_eventos=self.chk_grabacion_guardar.isChecked(),
        )
        self.recording_worker.moveToThread(self.recording_thread)
        self.recording_thread.started.connect(self.recording_worker.run)
        self.recording_worker.frame_ready.connect(self.update_recording_video_frame)
        self.recording_worker.log.connect(self.grabaciones_log.write)
        self.recording_worker.progress.connect(self.update_recording_progress)
        self.recording_worker.event_detected.connect(self.on_monitor_event_detected)
        self.recording_worker.finished.connect(self.on_recording_analysis_finished)
        self.recording_thread.start()

        self.progress_grabacion.setValue(0)
        self.btn_analizar_grabacion.setEnabled(False)
        self.btn_stop_grabacion.setEnabled(True)
        self.grabaciones_log.write("Análisis de grabación iniciado.")

    def stop_recording_analysis(self):
        if self.recording_worker:
            self.recording_worker.stop()
            self.grabaciones_log.write("Solicitud de detención enviada al análisis de grabación.")

    def update_recording_progress(self, current, total):
        if total and total > 0:
            value = int(min(100, max(0, (current / total) * 100)))
            self.progress_grabacion.setValue(value)
        else:
            self.progress_grabacion.setValue(0)

    def on_recording_analysis_finished(self):
        self.grabaciones_log.write("Análisis de grabación finalizado.")
        if self.recording_thread:
            self.recording_thread.quit()
            self.recording_thread.wait()
        self.recording_thread = None
        self.recording_worker = None
        self.btn_stop_grabacion.setEnabled(False)
        self.update_grabacion_actions()
        self.refresh_eventos(preserve_position=False)

    def refresh_monitors(self):
        self.combo_monitor.clear()
        try:
            with mss.mss() as sct:
                for i, monitor in enumerate(sct.monitors):
                    if i == 0:
                        continue
                    text = f"Monitor {i} | {monitor['width']}x{monitor['height']} | X:{monitor['left']} Y:{monitor['top']}"
                    self.combo_monitor.addItem(text, i)
            self.monitor_log.write("Monitores detectados.")
        except Exception as exc:
            self.monitor_log.write(f"Error detectando monitores: {exc}")

    def start_integrated_monitor(self):
        if not self.is_operator_or_admin():
            QMessageBox.warning(self, "Permiso", "Tu rol no permite iniciar monitoreo.")
            return
        if self.monitor_thread and self.monitor_thread.isRunning():
            QMessageBox.warning(self, "Monitoreo activo", "El monitoreo ya está en ejecución.")
            return

        monitor_id = self.combo_monitor.currentData()
        if monitor_id is None:
            QMessageBox.warning(self, "Monitor", "Selecciona un monitor.")
            return

        preview_w, preview_h = [int(x) for x in self.combo_resolucion.currentText().split("x")]

        self.monitor_thread = QThread()
        self.monitor_worker = IntegratedMonitorWorker(
            project_root=self.project_root,
            monitor_id=int(monitor_id),
            segmentos=self.combo_segmentos.currentText(),
            categoria=self.combo_categoria.currentText(),
            codigo_objetivo=self.input_codigo.text().strip(),
            nombre_objetivo=self.input_nombre.text().strip(),
            umbral=float(self.spin_umbral.value()),
            procesar_cada=int(self.spin_procesar.value()),
            guardar_eventos=self.chk_guardar.isChecked(),
            preview_width=preview_w,
            preview_height=preview_h,
        )

        self.monitor_worker.moveToThread(self.monitor_thread)
        self.monitor_thread.started.connect(self.monitor_worker.run)
        self.monitor_worker.frame_ready.connect(self.update_video_frame)
        if hasattr(self.monitor_worker, "status_ready"):
            self.monitor_worker.status_ready.connect(self.update_monitor_status)
        self.monitor_worker.log.connect(self.monitor_log.write)
        self.monitor_worker.event_detected.connect(self.on_monitor_event_detected)
        self.monitor_worker.finished.connect(self.on_integrated_finished)

        self.monitor_thread.start()

        self.status_badge.setText("● Monitoreando")
        self.status_badge.setProperty("active", "true")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

        self.monitor_log.write("Monitoreo integrado iniciado.")

    def stop_integrated_monitor(self):
        if self.monitor_worker:
            self.monitor_worker.stop()
            self.monitor_log.write("Solicitud de detención enviada.")

    def update_video_frame(self, image):
        if self.isMinimized():
            return
        pixmap = QPixmap.fromImage(image)
        self.video_preview.setPixmap(
            pixmap.scaled(self.video_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def update_recording_video_frame(self, image):
        if self.isMinimized() or not hasattr(self, "recording_video_preview"):
            return
        pixmap = QPixmap.fromImage(image)
        self.recording_video_preview.setPixmap(
            pixmap.scaled(
                self.recording_video_preview.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )

    def update_monitor_status(self, data):
        if not hasattr(self, "lbl_match_count"):
            return
        total = int(data.get("total", 0) or 0)
        positives = int(data.get("positives", 0) or 0)
        window = int(data.get("window", 0) or 0)
        nombre = data.get("nombre") or "Sin coincidencias"
        categoria = data.get("categoria") or "-"
        score = data.get("score")
        self.lbl_match_count.setText(str(total))
        if score is not None:
            self.lbl_last_person.setText(f"{nombre} · {float(score):.3f}")
        else:
            self.lbl_last_person.setText(str(nombre))
        self.lbl_last_group.setText(f"Grupo: {categoria}")
        self.lbl_validation_count.setText(f"Lecturas: {positives}/{window}")

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.apply_monitor_power_mode()

    def apply_monitor_power_mode(self):
        if not self.monitor_worker or not getattr(self, "cfg_ahorro_minimizar", None) or not self.cfg_ahorro_minimizar.isChecked():
            return
        try:
            self.monitor_worker.set_low_power(self.isMinimized())
        except RuntimeError:
            pass

    def on_monitor_event_detected(self, event):
        categoria = str(event.get("categoria") or "").upper()
        nombre = event.get("nombre") or "NO_IDENTIFICADO"
        score = event.get("score")
        event_id = event.get("id")

        self.play_event_sound(categoria)
        self.monitor_log.write(f"Alerta {categoria}: {nombre} | Score: {float(score):.4f}" if score is not None else f"Alerta {categoria}: {nombre}")

        estaba_minimizado = self.isMinimized()
        if estaba_minimizado:
            self.showNormal()
            self.raise_()
            self.activateWindow()

        self.set_page(3)
        self.refresh_eventos(preserve_position=False)

        if event_id:
            self.select_event_by_id(event_id)

        if estaba_minimizado and event_id:
            row = self.db.get_evento_by_id(event_id)
            if row:
                dialog = EventDetailDialog(self.project_root, row, self)
                dialog.exec()

    def play_event_sound(self, categoria):
        try:
            if os.name == "nt":
                import winsound
                if "VIP" in categoria:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                    QTimer.singleShot(180, lambda: winsound.MessageBeep(winsound.MB_ICONASTERISK))
                else:
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                return
        except Exception:
            pass

        QApplication.beep()
        if "VIP" in categoria:
            QTimer.singleShot(220, QApplication.beep)

    def select_event_by_id(self, event_id):
        event_id = str(event_id)
        for row in range(self.table_eventos.rowCount()):
            item = self.table_eventos.item(row, 0)
            if item and item.text() == event_id:
                self.table_eventos.selectRow(row)
                self.table_eventos.scrollToItem(item)
                self.update_event_preview()
                return True
        return False

    def on_integrated_finished(self):
        self.monitor_log.write("Monitoreo integrado finalizado.")

        if self.monitor_thread:
            self.monitor_thread.quit()
            self.monitor_thread.wait()

        self.monitor_thread = None
        self.monitor_worker = None
        self.recording_thread = None
        self.recording_worker = None

        self.status_badge.setText("● Detenido")
        self.status_badge.setProperty("active", "false")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

        self.refresh_eventos()

    def refresh_live_data(self):
        if self.stack.currentIndex() == 2:
            self.refresh_usuarios()
        # Eventos solo se refresca si el operador activa Auto actualizar.
        if self.stack.currentIndex() == 3 and self.chk_auto_refresh_eventos.isChecked():
            self.refresh_eventos(preserve_position=True)

    def refresh_groups(self):
        grupos = self.db.get_grupos()
        self.table_grupos.setRowCount(len(grupos))

        current_user_group = self.usuario_grupo.currentText() if self.usuario_grupo.count() else ""
        current_rec_group = self.combo_grabacion_grupo.currentText() if hasattr(self, "combo_grabacion_grupo") and self.combo_grabacion_grupo.count() else ""
        self.usuario_grupo.clear()
        self.combo_categoria.clear()
        self.combo_categoria.addItem("TODOS")
        if hasattr(self, "combo_grabacion_grupo"):
            self.combo_grabacion_grupo.blockSignals(True)
            self.combo_grabacion_grupo.clear()
            self.combo_grabacion_grupo.addItem("TODOS")

        for r, row in enumerate(grupos):
            grupo_id, nombre, descripcion, activo, fecha = row
            values = [grupo_id, nombre, descripcion, "Sí" if activo else "No", fecha]
            for c, value in enumerate(values):
                self.table_grupos.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
            if activo:
                self.usuario_grupo.addItem(nombre)
                self.combo_categoria.addItem(nombre)
                if hasattr(self, "combo_grabacion_grupo"):
                    self.combo_grabacion_grupo.addItem(nombre)

        if hasattr(self, "combo_grabacion_grupo"):
            if current_rec_group:
                idx_rec = self.combo_grabacion_grupo.findText(current_rec_group)
                if idx_rec >= 0:
                    self.combo_grabacion_grupo.setCurrentIndex(idx_rec)
            self.combo_grabacion_grupo.blockSignals(False)
            self.refresh_grabacion_personas()

        if current_user_group:
            idx = self.usuario_grupo.findText(current_user_group)
            if idx >= 0:
                self.usuario_grupo.setCurrentIndex(idx)

    def refresh_usuarios(self):
        rows = self.db.get_personas()
        self.table_usuarios.setRowCount(len(rows))

        for r, row in enumerate(rows):
            user_id, nombre, codigo, grupo, activo, observacion, fecha, carpeta, embeddings = row
            values = [user_id, nombre, codigo, grupo, "Sí" if activo else "No", observacion, fecha, carpeta, embeddings]
            for c, value in enumerate(values):
                self.table_usuarios.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))

    def get_selected_user_id(self):
        row = self.table_usuarios.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Usuario", "Selecciona un usuario en la tabla.")
            return None
        item = self.table_usuarios.item(row, 0)
        return int(item.text()) if item else None

    def get_selected_group_id(self):
        row = self.table_grupos.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Grupo", "Selecciona un grupo en la tabla.")
            return None
        item = self.table_grupos.item(row, 0)
        return int(item.text()) if item else None

    def select_user_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Seleccionar imagen", str(self.project_root / "data" / "rostros_autorizados"), "Imágenes (*.jpg *.jpeg *.png *.bmp);;Todos los archivos (*.*)")
        if path:
            self.usuario_imagen.setText(path)

    def select_user_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta de imágenes", str(self.project_root / "data" / "rostros_autorizados"))
        if path:
            self.usuario_carpeta.setText(path)

    def clear_user_form(self):
        self.usuario_nombre.clear()
        self.usuario_codigo.clear()
        if self.usuario_grupo.count():
            self.usuario_grupo.setCurrentIndex(0)
        self.usuario_observacion.setText("Registro desde UI")
        self.usuario_imagen.clear()
        self.usuario_carpeta.clear()

    def register_user_image(self):
        nombre = self.usuario_nombre.text().strip()
        codigo = self.usuario_codigo.text().strip()
        grupo = self.usuario_grupo.currentText().strip()
        observacion = self.usuario_observacion.text().strip()
        imagen = self.usuario_imagen.text().strip()

        if not nombre or not imagen:
            QMessageBox.warning(self, "Datos incompletos", "Ingresa nombre y selecciona una imagen.")
            return

        script = self.project_root / "app" / "registrar_persona.py"
        cmd = [python_executable(), str(script), "--nombre", nombre, "--imagen", imagen, "--categoria", grupo]
        if codigo:
            cmd.extend(["--codigo", codigo])
        if observacion:
            cmd.extend(["--observacion", observacion])
        self.start_task(cmd, "Registro de imagen iniciado...")

    def register_user_folder(self):
        nombre = self.usuario_nombre.text().strip()
        codigo = self.usuario_codigo.text().strip()
        grupo = self.usuario_grupo.currentText().strip()
        observacion = self.usuario_observacion.text().strip()
        carpeta = self.usuario_carpeta.text().strip()

        if not nombre or not codigo or not carpeta:
            QMessageBox.warning(self, "Datos incompletos", "Ingresa nombre, código y selecciona una carpeta.")
            return

        script = self.project_root / "app" / "registrar_carpeta_persona.py"
        cmd = [python_executable(), str(script), "--nombre", nombre, "--codigo", codigo, "--carpeta", carpeta, "--categoria", grupo]
        if observacion:
            cmd.extend(["--observacion", observacion])
        self.start_task(cmd, "Registro de carpeta iniciado...")

    def start_task(self, cmd, message):
        if self.task_runner.is_running():
            QMessageBox.warning(self, "Proceso ocupado", "Ya hay un registro en ejecución.")
            return
        self.usuarios_log.write(message)
        self.usuarios_log.write("Comando preparado para ejecución local. Rutas sensibles ocultas.")
        self.task_runner.start(cmd)

    def on_task_output(self, text):
        self.usuarios_log.write(text)

    def on_task_finished(self, code):
        self.usuarios_log.write(f"Proceso finalizado. Código: {code}")
        self.refresh_groups()
        self.refresh_usuarios()

    def set_selected_user_active(self, active):
        user_id = self.get_selected_user_id()
        if user_id is None:
            return
        self.db.set_user_active(user_id, active)
        self.refresh_usuarios()
        self.refresh_auditoria()
        self.refresh_system_status()

    def change_selected_user_group(self):
        user_id = self.get_selected_user_id()
        if user_id is None:
            return
        grupos = [self.usuario_grupo.itemText(i) for i in range(self.usuario_grupo.count())]
        if not grupos:
            QMessageBox.warning(self, "Grupos", "No existen grupos activos.")
            return
        grupo, ok = QInputDialog.getItem(self, "Cambiar grupo", "Selecciona nuevo grupo:", grupos, 0, False)
        if ok and grupo:
            self.db.update_user_group(user_id, grupo)
            self.refresh_usuarios()
            self.refresh_auditoria()

    def delete_selected_user_embeddings(self):
        user_id = self.get_selected_user_id()
        if user_id is None:
            return
        respuesta = QMessageBox.question(self, "Eliminar embeddings", "¿Eliminar todos los embeddings del usuario seleccionado?")
        if respuesta == QMessageBox.Yes:
            self.db.delete_user_embeddings(user_id)
            self.refresh_usuarios()
            self.refresh_auditoria()
            self.refresh_system_status()

    def delete_selected_user(self):
        user_id = self.get_selected_user_id()
        if user_id is None:
            return
        respuesta = QMessageBox.question(
            self,
            "Dar de baja usuario",
            "¿Dar de baja al usuario seleccionado?\n\nEsto NO elimina sus registros de forma física; solo lo deja inactivo para conservar trazabilidad."
        )
        if respuesta == QMessageBox.Yes:
            self.db.delete_user(user_id, delete_embeddings=False, hard_delete=False)
            self.refresh_usuarios()
            self.refresh_auditoria()
            self.refresh_system_status()

    def delete_selected_user_definitive(self):
        user_id = self.get_selected_user_id()
        if user_id is None:
            return
        respuesta = QMessageBox.question(
            self,
            "Eliminar definitivo",
            "¿Eliminar DEFINITIVAMENTE al usuario y sus embeddings?\n\nEsta acción solo debería usarse por administrador."
        )
        if respuesta == QMessageBox.Yes:
            self.db.delete_user(user_id, delete_embeddings=True, hard_delete=True)
            self.refresh_usuarios()
            self.refresh_auditoria()
            self.refresh_system_status()

    def create_group(self):
        nombre = self.grupo_nombre.text().strip()
        descripcion = self.grupo_descripcion.text().strip()
        if not nombre:
            QMessageBox.warning(self, "Grupo", "Ingresa un nombre de grupo.")
            return
        self.db.create_group(nombre, descripcion)
        self.refresh_auditoria()
        self.refresh_system_status()
        self.grupo_nombre.clear()
        self.grupo_descripcion.clear()
        self.refresh_groups()

    def delete_selected_group(self):
        group_id = self.get_selected_group_id()
        if group_id is None:
            return
        respuesta = QMessageBox.question(self, "Eliminar grupo", "¿Eliminar el grupo seleccionado? No debe tener usuarios asignados.")
        if respuesta == QMessageBox.Yes:
            try:
                self.db.delete_group(group_id)
                self.refresh_groups()
                self.refresh_auditoria()
                self.refresh_system_status()
            except Exception as exc:
                QMessageBox.warning(self, "No se pudo eliminar", str(exc))

    def clear_event_filters(self):
        self.event_fecha_desde.setDate(QDate.currentDate().addMonths(-1))
        self.event_fecha_hasta.setDate(QDate.currentDate())
        self.event_usuario.clear()
        self.event_resultado.clear()
        self.event_estado_revision.setCurrentText("TODOS")
        self.event_ordenar_por.setCurrentText("fecha")
        self.event_orden.setCurrentText("DESC")
        self.event_limite.setValue(300)
        self.refresh_eventos()

    def refresh_eventos(self, preserve_position=False):
        selected_event_id = None
        scroll_value = 0

        if preserve_position:
            selected_items = self.table_eventos.selectedItems()
            if selected_items:
                row = selected_items[0].row()
                id_item = self.table_eventos.item(row, 0)
                selected_event_id = id_item.text() if id_item else None
            scroll_value = self.table_eventos.verticalScrollBar().value()

        fecha_desde = self.event_fecha_desde.date().toString("yyyy-MM-dd")
        fecha_hasta = self.event_fecha_hasta.date().toString("yyyy-MM-dd")
        usuario = self.event_usuario.text().strip()
        resultado = self.event_resultado.text().strip()
        estado_revision = self.event_estado_revision.currentText()
        order_by = self.event_ordenar_por.currentText()
        order_dir = self.event_orden.currentText()
        limit = self.event_limite.value()

        self.table_eventos.setUpdatesEnabled(False)
        self.table_eventos.blockSignals(True)
        self.table_eventos.setSortingEnabled(False)

        try:
            rows = self.db.get_eventos_filtered(
                fecha_desde=fecha_desde,
                fecha_hasta=fecha_hasta,
                usuario=usuario,
                resultado=resultado,
                estado_revision=None if estado_revision == "TODOS" else estado_revision,
                order_by=order_by,
                order_dir=order_dir,
                limit=limit,
            )

            self.table_eventos.clearSelection()
            self.table_eventos.setRowCount(len(rows))

            row_to_restore = None
            for r, row in enumerate(rows):
                event_id, fecha, persona, similitud, resultado, imagen, estado = row
                similitud_txt = "N/A" if similitud is None else f"{float(similitud):.4f}"
                values = [event_id, fecha, persona or "NO_IDENTIFICADO", similitud_txt, resultado, estado, imagen]
                for c, value in enumerate(values):
                    item = QTableWidgetItem("" if value is None else str(value))
                    if c == 0:
                        item.setTextAlignment(Qt.AlignCenter)
                    self.table_eventos.setItem(r, c, item)
                if selected_event_id is not None and str(event_id) == str(selected_event_id):
                    row_to_restore = r

            if preserve_position:
                if row_to_restore is not None:
                    self.table_eventos.selectRow(row_to_restore)
                    self.table_eventos.scrollToItem(self.table_eventos.item(row_to_restore, 0))
                else:
                    self.table_eventos.verticalScrollBar().setValue(scroll_value)
        finally:
            self.table_eventos.blockSignals(False)
            self.table_eventos.setUpdatesEnabled(True)
            self.update_event_preview()

    def get_event_row_data(self, row):
        values = []
        for col in range(7):
            item = self.table_eventos.item(row, col)
            values.append(item.text() if item else "")

        event_id = int(values[0])
        fecha = values[1]
        usuario = values[2]
        try:
            similitud = float(values[3]) if values[3] != "N/A" else None
        except ValueError:
            similitud = None
        resultado = values[4]
        estado = values[5]
        imagen = values[6]
        return (event_id, fecha, usuario, similitud, resultado, imagen, estado)

    def resolve_event_image_path(self, imagen):
        if not imagen:
            return None
        p = Path(str(imagen))
        if p.exists():
            return p
        return self.project_root / p

    def update_event_preview(self):
        if not hasattr(self, "event_preview_info"):
            return
        row = self.table_eventos.currentRow()
        if row < 0:
            self.event_preview_info.setText("Sin selección.")
            self.event_preview_image.setText("Selecciona un evento")
            self.event_preview_image.setPixmap(QPixmap())
            self.btn_preview_open.setEnabled(False)
            self._selected_event_image_path = None
            return

        data = self.get_event_row_data(row)
        event_id, fecha, usuario, similitud, resultado, imagen = data
        similitud_txt = "N/A" if similitud is None else f"{float(similitud):.4f}"
        self.event_preview_info.setText(
            f"Evento: #{event_id}\n"
            f"Fecha: {fecha}\n"
            f"Usuario: {usuario or 'NO_IDENTIFICADO'}\n"
            f"Similitud: {similitud_txt}\n"
            f"Resultado: {resultado}"
        )

        image_path = self.resolve_event_image_path(imagen)
        self._selected_event_image_path = image_path if image_path and image_path.exists() else None

        if self._selected_event_image_path:
            pixmap = QPixmap(str(self._selected_event_image_path))
            self.event_preview_image.setPixmap(
                pixmap.scaled(300, 230, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
            self.btn_preview_open.setEnabled(True)
        else:
            self.event_preview_image.setPixmap(QPixmap())
            self.event_preview_image.setText("Sin imagen")
            self.btn_preview_open.setEnabled(False)

    def open_selected_event_image(self):
        image_path = getattr(self, "_selected_event_image_path", None)
        if image_path and image_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(image_path)))

    def show_event_detail(self, row, column):
        data = self.get_event_row_data(row)[:6]
        dialog = EventDetailDialog(self.project_root, data, self)
        dialog.exec()

    def selected_event_id(self):
        row = self.table_eventos.currentRow()
        if row < 0:
            return None
        item = self.table_eventos.item(row, 0)
        return int(item.text()) if item and item.text().isdigit() else None

    def set_selected_event_status(self, estado):
        event_id = self.selected_event_id()
        if not event_id:
            QMessageBox.information(self, "Eventos", "Selecciona un evento.")
            return
        nota = None
        if estado in {"FALSO_POSITIVO", "DESCARTADO"}:
            nota, ok = QInputDialog.getText(self, "Nota de revisión", "Nota opcional:")
            if not ok:
                return
        try:
            self.db.update_event_review_status(event_id, estado, nota, self.current_user["usuario"])
            self.refresh_eventos(preserve_position=True)
            self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def generate_thesis_report(self):
        try:
            out = self.db.generate_thesis_report_csv(
                self.event_fecha_desde.date().toString("yyyy-MM-dd"),
                self.event_fecha_hasta.date().toString("yyyy-MM-dd"),
            )
            self.report_log.write(f"Reporte de tesis generado: {out}")
            QMessageBox.information(self, "Reporte generado", f"Archivo generado:\n{out}")
            self.refresh_system_status(); self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error reporte", str(exc))

    def export_csv(self):
        script = self.project_root / "app" / "exportar_eventos_csv.py"
        if not script.exists():
            QMessageBox.warning(self, "No encontrado", f"No existe: {script}")
            return
        try:
            result = subprocess.run([python_executable(), str(script)], cwd=str(self.project_root), capture_output=True, text=True, encoding="utf-8", errors="replace")
            output = ((result.stdout or "") + (result.stderr or "")).strip() or "Proceso finalizado."
            self.report_log.write(output)
            self.monitor_log.write(output)
            self.refresh_eventos()
            self.refresh_system_status()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))


    def refresh_system_status(self):
        if not hasattr(self, "system_status"):
            return
        try:
            status = self.db.get_system_status()
            lines = []
            for key, value in status.items():
                lines.append(f"{key}: {value}")
            self.system_status.setText("\n".join(lines))
        except Exception as exc:
            self.system_status.setText(f"No se pudo leer el estado del sistema: {exc}")

    def refresh_auditoria(self):
        if not hasattr(self, "table_auditoria"):
            return
        try:
            rows = self.db.get_auditoria(limit=200)
            self.table_auditoria.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    self.table_auditoria.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
        except Exception as exc:
            self.system_status.setText(f"No se pudo leer auditoría: {exc}")

    def backup_database(self):
        if not self.is_admin():
            QMessageBox.warning(self, "Permiso", "Solo ADMIN puede respaldar la base de datos.")
            return
        try:
            salida = self.db.backup_database()
            QMessageBox.information(self, "Backup creado", f"Respaldo generado:\n{salida}")
            self.refresh_system_status()
            self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error backup", str(exc))

    def cleanup_old_events(self):
        if not self.is_admin():
            QMessageBox.warning(self, "Permiso", "Solo ADMIN puede limpiar eventos.")
            return
        dias = int(self.retention_days.value())
        respuesta = QMessageBox.question(
            self,
            "Limpiar eventos antiguos",
            f"¿Eliminar eventos con más de {dias} días y sus capturas asociadas?"
        )
        if respuesta != QMessageBox.Yes:
            return
        try:
            eventos, archivos = self.db.cleanup_old_events(retention_days=dias, delete_files=True)
            QMessageBox.information(self, "Limpieza finalizada", f"Eventos eliminados: {eventos}\nArchivos eliminados: {archivos}")
            self.refresh_eventos()
            self.refresh_system_status()
            self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error limpieza", str(exc))

    def cleanup_old_recordings(self):
        if not self.is_admin():
            QMessageBox.warning(self, "Permiso", "Solo ADMIN puede limpiar grabaciones.")
            return
        dias = int(self.recording_retention_days.value())
        respuesta = QMessageBox.question(
            self,
            "Limpiar grabaciones antiguas",
            f"¿Eliminar grabaciones con más de {dias} días desde data/grabaciones?"
        )
        if respuesta != QMessageBox.Yes:
            return
        try:
            archivos = self.db.cleanup_old_recordings(retention_days=dias)
            QMessageBox.information(self, "Limpieza finalizada", f"Grabaciones eliminadas: {archivos}")
            self.refresh_grabaciones(); self.refresh_system_status(); self.refresh_auditoria()
        except Exception as exc:
            QMessageBox.critical(self, "Error limpieza", str(exc))

    def open_folder(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(folder)
        except Exception as exc:
            QMessageBox.warning(self, "Error", f"No se pudo abrir la carpeta:\n{exc}")
