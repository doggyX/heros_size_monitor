import sys
import os
import json
import time
from pathlib import Path
from datetime import datetime
import logging

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QLineEdit, QPushButton, QLabel, QMessageBox, QTableWidget, 
    QTableWidgetItem, QScrollArea, QMenu, QInputDialog,
    QSystemTrayIcon, QDialog, QFileDialog, QProgressBar
)
from PySide6.QtGui import QIcon, QFont, QAction
from PySide6.QtCore import Qt, QTimer, QThread, Signal

# 导入原有的监控逻辑
import main
from main import FolderMonitor

# 设置GUI模式标识
main.is_gui_mode = True

# 设置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('folder_monitor_gui.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 配置文件路径
CONFIG_FILE = Path('app_config.json')
ADMIN_PASSWORD = '987010'  # 管理员密码
DEFAULT_MONITOR_PATH = r'\\172.16.60.100\112000 实验室\押出在线数据NOW_TEST'

class GenerateDialog(QDialog):
    """单独生成图表的模态对话框"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('单独生成图表')
        self.setModal(True)
        self.resize(900, 150)
        
        # 初始化选择的文件和文件夹
        self.selected_files = []
        self.target_folder = ''
        
        self.init_ui()
    
    def init_ui(self):
        """初始化对话框UI"""
        layout = QVBoxLayout()
        
        # 第一行：选择CSV文件
        file_layout = QHBoxLayout()
        file_label = QLabel('选择CSV文件:')
        self.file_line_edit = QLineEdit()
        self.file_line_edit.setReadOnly(True)
        file_btn = QPushButton('浏览')
        file_btn.clicked.connect(self.select_files)
        
        file_layout.addWidget(file_label)
        file_layout.addWidget(self.file_line_edit, 1)
        file_layout.addWidget(file_btn)
        layout.addLayout(file_layout)
        
        # 第二行：选择目标文件夹
        folder_layout = QHBoxLayout()
        folder_label = QLabel('选择目标文件夹:')
        self.folder_line_edit = QLineEdit()
        self.folder_line_edit.setReadOnly(True)
        folder_btn = QPushButton('浏览')
        folder_btn.clicked.connect(self.select_folder)
        
        folder_layout.addWidget(folder_label)
        folder_layout.addWidget(self.folder_line_edit, 1)
        folder_layout.addWidget(folder_btn)
        layout.addLayout(folder_layout)
        
        # 第三行：确定和取消按钮
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        
        cancel_btn = QPushButton('取消')
        cancel_btn.clicked.connect(self.reject)
        
        ok_btn = QPushButton('确定')
        ok_btn.clicked.connect(self.accept)
        ok_btn.setStyleSheet('background-color: #4CAF50; color: white;')
        
        button_layout.addWidget(cancel_btn)
        button_layout.addWidget(ok_btn)
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
    
    def select_files(self):
        """选择CSV文件"""
        files, _ = QFileDialog.getOpenFileNames(
            self, 
            '选择CSV文件', 
            '', 
            'CSV Files (*.csv);;All Files (*)'
        )
        if files:
            self.selected_files = files
            # 显示选择的文件数量
            self.file_line_edit.setText(f'已选择 {len(files)} 个文件')
    
    def select_folder(self):
        """选择目标文件夹"""
        folder = QFileDialog.getExistingDirectory(
            self, 
            '选择目标文件夹', 
            ''
        )
        if folder:
            self.target_folder = folder
            self.folder_line_edit.setText(folder)


class MonitorThread(QThread):
    """监控线程"""
    log_signal = Signal(str)
    error_signal = Signal(str)
    file_processed_signal = Signal(str)
    main_log_signal = Signal(str)  # 用于接收来自main.py的日志信号
    
    def __init__(self, monitor_path, config):
        super().__init__()
        self.monitor_path = monitor_path
        self.config = config
        self.running = False
        self.monitor = None  # 保存monitor实例引用，便于动态更新
        
        # 配置main.py的日志重定向到GUI
        if hasattr(main, 'GUILogHandler'):
            # 为main.py的根日志记录器添加GUI处理器
            root_logger = logging.getLogger()
            # 移除现有的StreamHandler
            for handler in list(root_logger.handlers):
                if isinstance(handler, logging.StreamHandler):
                    root_logger.removeHandler(handler)
            # 添加自定义GUI日志处理器
            gui_handler = main.GUILogHandler(self.main_log_signal)
            gui_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
            root_logger.addHandler(gui_handler)
            # 同时为main模块的日志记录器添加处理器
            main_logger = logging.getLogger('main')
            main_logger.addHandler(gui_handler)
    
    def run(self):
        """运行监控"""
        try:
            self.running = True
            self.monitor = FolderMonitor(self.monitor_path)
            
            # 加载配置（覆盖默认加载行为）
            self.monitor.config = self.config
            self.monitor.running = True  # 确保monitor的running属性被正确设置
            
            self.log_signal.emit(f"开始监控文件夹: {self.monitor_path}")
            
            # 手动实现监控循环，而不是调用monitor.run()
            while self.running and self.monitor.running:
                self.monitor.scan_all_folders()
                # 保存已处理文件列表
                self.monitor.save_processed_files()
                time.sleep(self.monitor.check_interval)
            
        except Exception as e:
            self.error_signal.emit(f"监控错误: {str(e)}")
            logger.error(f"监控线程错误: {e}")
        finally:
            self.running = False
            if self.monitor:
                self.monitor.running = False
                # 发生异常或正常退出时都保存已处理文件列表
                self.monitor.save_processed_files()
    
    def stop(self):
        """停止监控"""
        self.running = False
        # 停止时保存已处理文件列表
        if self.monitor:
            self.monitor.save_processed_files()

class MainWindow(QMainWindow):
    """主窗口"""
    
    def __init__(self):
        super().__init__()
        self.monitor_thread = None
        self.original_monitor_path = DEFAULT_MONITOR_PATH
        self.config = []
        self.exiting = False
        
        self.init_ui()
        self.load_config()
        self.setup_tray()
    
    def init_ui(self):
        """初始化UI"""
        self.setWindowTitle('押出在线数据监控')
        self.setGeometry(100, 100, 950, 600)
        
        # 设置窗口图标（与托盘相同）
        self.setWindowIcon(self.create_window_icon())
        
        # 创建中心部件
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        # 主布局
        main_layout = QVBoxLayout(central_widget)
        
        # 监控文件夹输入区域
        folder_layout = QHBoxLayout()
        folder_label = QLabel('监控文件夹路径:')
        folder_label.setFont(QFont('Arial', 10, QFont.Weight.Bold))
        self.folder_input = QLineEdit(DEFAULT_MONITOR_PATH)
        self.folder_input.setReadOnly(True)
        self.folder_input.setStyleSheet('background-color: #f0f0f0;')
        
        self.edit_button = QPushButton('修改')
        self.edit_button.clicked.connect(self.edit_monitor_path)
        
        folder_layout.addWidget(folder_label)
        folder_layout.addWidget(self.folder_input)
        folder_layout.addWidget(self.edit_button)
        
        main_layout.addLayout(folder_layout)
        
        # 日志显示区域
        log_layout = QHBoxLayout()
        log_label = QLabel('监控日志:')
        log_label.setFont(QFont('Arial', 10, QFont.Weight.Bold))
        
        clear_log_button = QPushButton('清除日志')
        clear_log_button.clicked.connect(self.clear_log)
        
        log_layout.addWidget(log_label)
        log_layout.addStretch()
        log_layout.addWidget(clear_log_button)
        main_layout.addLayout(log_layout)
        
        # 日志滚动区域
        self.log_scroll = QScrollArea()
        self.log_scroll.setWidgetResizable(True)
        
        self.log_display = QLabel()
        self.log_display.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.log_display.setWordWrap(True)
        self.log_display.setStyleSheet('background-color: #f8f8f8; border: 1px solid #ddd; padding: 10px;')
        
        self.log_scroll.setWidget(self.log_display)
        main_layout.addWidget(self.log_scroll, 1)
        
        # 配置区域
        config_label = QLabel(
    r'''配置规则（请输入多行画图配置规则，点击'开始监控'运行, 点击'单独生成'可单独按此规则批量转换CSV文件到图片）
开始运行后不可停止，需要停止请在右下角托盘右击退出 运行中可以添加配置行，点击'保存修改'后生效'''
)
        config_label.setFont(QFont('Arial', 10, QFont.Weight.Bold))
        main_layout.addWidget(config_label)
        
        # 滚动区域
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        
        # 配置表格
        self.config_table = QTableWidget(0, 9)  # 7个配置字段 + 2个操作按钮
        self.config_table.setHorizontalHeaderLabels([
            '文件夹名', '厚度上限', '厚度下限', '宽度上限', '宽度下限', '厚度边距', '宽度边距', '操作', '生成'
        ])
        self.config_table.setColumnWidth(0, 150)
        self.config_table.setColumnWidth(1, 100)
        self.config_table.setColumnWidth(2, 100)
        self.config_table.setColumnWidth(3, 100)
        self.config_table.setColumnWidth(4, 100)
        self.config_table.setColumnWidth(5, 100)
        self.config_table.setColumnWidth(6, 100)
        self.config_table.setColumnWidth(7, 80)
        self.config_table.setColumnWidth(8, 80)
        
        scroll_area.setWidget(self.config_table)
        main_layout.addWidget(scroll_area, 1)
        
        # 添加配置行按钮
        add_row_button = QPushButton('添加配置行')
        add_row_button.clicked.connect(self.add_config_row)
        main_layout.addWidget(add_row_button)
        
        # 保存配置按钮
        self.save_button = QPushButton('保存修改')
        self.save_button.clicked.connect(self.save_config_changes)
        self.save_button.setStyleSheet('background-color: #4CAF50; color: white;')
        main_layout.addWidget(self.save_button)
        
        # 开始监控按钮
        self.start_button = QPushButton('开始监控')
        self.start_button.clicked.connect(self.start_monitoring)
        self.start_button.setStyleSheet('background-color: #2196F3; color: white; font-size: 14px; padding: 10px;')
        main_layout.addWidget(self.start_button)
        
        # 添加提示信息
        help_label = QLabel('有问题？找质量管理部刘鑫')
        help_label.setFont(QFont('Arial', 9, QFont.Weight.Bold))
        help_label.setStyleSheet('color: #555; padding: 5px; margin-top: 10px;')
        help_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        main_layout.addWidget(help_label)
    
    def edit_monitor_path(self):
        """修改监控文件夹路径"""
        # 弹出密码对话框
        password, ok = QInputDialog.getText(
            self, '管理员认证', '请输入管理员密码:', 
            echo=QLineEdit.EchoMode.Password
        )
        
        if ok and password == ADMIN_PASSWORD:
            new_path, ok = QInputDialog.getText(
                self, '修改监控路径', '请输入新的监控文件夹路径:',
                text=self.folder_input.text()
            )
            
            if ok and new_path:
                old_path = self.folder_input.text()
                self.folder_input.setText(new_path)
                self.original_monitor_path = new_path
                
                # 如果监控正在运行，实时更新监控路径
                if hasattr(self, 'monitor_thread') and self.monitor_thread and self.monitor_thread.running:
                    # 更新监控线程的监控路径
                    if hasattr(self.monitor_thread, 'monitor'):
                        self.monitor_thread.monitor.root_folder = Path(new_path)
                        self.show_log(f"监控路径已从 {old_path} 更改为 {new_path}")
                
                QMessageBox.information(self, '成功', '监控路径已更新!')
        elif ok:
            QMessageBox.warning(self, '错误', '密码错误!')
    
    def add_config_row(self):
        """添加配置行"""
        row_count = self.config_table.rowCount()
        self.config_table.insertRow(row_count)
        
        # 初始化空单元格
        for col in range(7):
            self.config_table.setItem(row_count, col, QTableWidgetItem(''))
        
        # 添加删除按钮
        delete_btn = QPushButton('删除')
        delete_btn.clicked.connect(lambda checked, r=row_count: self.delete_config_row(r))
        self.config_table.setCellWidget(row_count, 7, delete_btn)
        
        # 添加单独生成按钮
        generate_btn = QPushButton('单独生成')
        generate_btn.clicked.connect(lambda checked, r=row_count: self.generate_separately(r))
        self.config_table.setCellWidget(row_count, 8, generate_btn)
        
    def delete_config_row(self, row):
        """删除配置行"""
        self.config_table.removeRow(row)
    
    def generate_separately(self, row):
        """单独生成图表"""
        # 获取该行的配置信息
        folder_name_item = self.config_table.item(row, 0)
        thickness_upper_item = self.config_table.item(row, 1)
        thickness_lower_item = self.config_table.item(row, 2)
        width_upper_item = self.config_table.item(row, 3)
        width_lower_item = self.config_table.item(row, 4)
        thickness_margin_item = self.config_table.item(row, 5)
        width_margin_item = self.config_table.item(row, 6)
        
        if not all([folder_name_item, thickness_upper_item, thickness_lower_item, 
                   width_upper_item, width_lower_item, thickness_margin_item, width_margin_item]):
            QMessageBox.warning(self, '警告', '配置不完整，请检查所有字段!')
            return
        
        # 获取配置值
        folder_name = folder_name_item.text().strip()
        thickness_upper_text = thickness_upper_item.text().strip()
        thickness_lower_text = thickness_lower_item.text().strip()
        width_upper_text = width_upper_item.text().strip()
        width_lower_text = width_lower_item.text().strip()
        thickness_margin_text = thickness_margin_item.text().strip()
        width_margin_text = width_margin_item.text().strip()
        
        # 验证所有字段非空
        if not all([folder_name, thickness_upper_text, thickness_lower_text, 
                   width_upper_text, width_lower_text, thickness_margin_text, width_margin_text]):
            QMessageBox.warning(self, '警告', '配置不完整，请检查所有字段!')
            return
            
        # 转换为浮点数，并处理可能的转换错误
        try:
            thickness_upper = float(thickness_upper_text)
            thickness_lower = float(thickness_lower_text)
            width_upper = float(width_upper_text)
            width_lower = float(width_lower_text)
            thickness_margin = float(thickness_margin_text)
            width_margin = float(width_margin_text)
        except ValueError as e:
            # 记录详细的错误信息
            logger.error(f"生成图表失败，配置值转换错误: {str(e)}")
            logger.error(f"配置信息: 文件夹={folder_name}, 厚度上限={thickness_upper_text}, 厚度下限={thickness_lower_text}, 宽度上限={width_upper_text}, 宽度下限={width_lower_text}, 厚度边距={thickness_margin_text}, 宽度边距={width_margin_text}")
            QMessageBox.warning(self, '警告', f'配置格式错误，请确保数值字段为有效数字!\n错误信息: {str(e)}')
            return
        
        # 计算基础值
        thickness_base = (thickness_upper + thickness_lower) / 2
        width_base = (width_upper + width_lower) / 2
        
        # 创建配置字典
        chart_config = {
            'folder_name': folder_name,
            'thickness': {
                'upper': thickness_upper,
                'lower': thickness_lower,
                'base': thickness_base,
                'margin': thickness_margin
            },
            'width': {
                'upper': width_upper,
                'lower': width_lower,
                'base': width_base,
                'margin': width_margin
            }
        }
        
        # 创建对话框
        dialog = GenerateDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected_files = dialog.selected_files
            target_folder = dialog.target_folder
            
            if not selected_files:
                QMessageBox.warning(self, '警告', '请选择要处理的CSV文件!')
                return
            
            if not target_folder:
                QMessageBox.warning(self, '警告', '请选择目标文件夹!')
                return
            
            # 处理文件
            monitor = FolderMonitor(self.folder_input.text())
            success_count = 0
            
            for csv_file in selected_files:
                try:
                    # 使用FolderMonitor的方法处理CSV文件
                    csv_path = Path(csv_file)
                    
                    # 创建图表文件夹
                    chart_folder = Path(target_folder)
                    chart_folder.mkdir(parents=True, exist_ok=True)
                    
                    # 生成厚度图表
                    thickness_success = monitor.create_chart(csv_path, chart_config, chart_folder, 'thickness')
                    # 生成宽度图表
                    width_success = monitor.create_chart(csv_path, chart_config, chart_folder, 'width')
                    
                    if thickness_success or width_success:
                        success_count += 1
                        self.show_log(f"成功处理文件: {csv_file}")
                        # 立即保存processed_files
                        monitor.save_processed_files()
                    else:
                        self.show_log(f"处理文件失败: {csv_file}")
                        
                except Exception as e:
                    self.show_log(f"处理文件时出错 {csv_file}: {str(e)}")
                    logger.error(f"处理文件时出错 {csv_file}: {str(e)}")
            
            if success_count > 0:
                QMessageBox.information(self, '成功', f'成功处理 {success_count} 个文件，图片已保存到 {target_folder}!')
            else:
                QMessageBox.warning(self, '警告', '所有文件处理失败!')
    
    def save_config_changes(self):
        """保存配置修改"""
        config_list = []
        row_count = self.config_table.rowCount()
        
        for row in range(row_count):
            row_data = []
            valid = True
            
            for col in range(7):
                item = self.config_table.item(row, col)
                if item is None or item.text().strip() == '':
                    valid = False
                    break
                row_data.append(item.text().strip())
            
            if valid:
                config_list.append(row_data)
        
        if not config_list:
            QMessageBox.warning(self, '警告', '请输入有效的配置规则!')
            return
        
        self.config = config_list
        self.save_config()
        
        # 重新加载监控配置
        if self.monitor_thread and self.monitor_thread.running:
            # 更新监控配置
            self.update_monitor_config()
            QMessageBox.information(self, '成功', '配置已更新并应用到监控!')
        else:
            QMessageBox.information(self, '成功', '配置已保存!')
            
    def update_monitor_config(self):
        """更新监控配置"""
        if hasattr(self, 'monitor_thread') and self.monitor_thread and hasattr(self.monitor_thread, 'monitor'):
            # 转换配置格式
            monitor_config = {}
            for config_row in self.config:
                folder_name = config_row[0]
                thickness_upper = float(config_row[1])
                thickness_lower = float(config_row[2])
                width_upper = float(config_row[3])
                width_lower = float(config_row[4])
                thickness_margin = float(config_row[5])
                width_margin = float(config_row[6])
                
                # 计算基础值（简单取中间值）
                thickness_base = (thickness_upper + thickness_lower) / 2
                width_base = (width_upper + width_lower) / 2
                
                monitor_config[folder_name] = {
                    'folder_name': folder_name,
                    'thickness': {
                        'upper': thickness_upper,
                        'lower': thickness_lower,
                        'base': thickness_base,
                        'margin': thickness_margin
                    },
                    'width': {
                        'upper': width_upper,
                        'lower': width_lower,
                        'base': width_base,
                        'margin': width_margin
                    }
                }
            
            # 更新监控线程中的配置
            self.monitor_thread.monitor.config = monitor_config
            logger.info('监控配置已更新')
    
    def start_monitoring(self):
        """开始监控"""
        if not self.config:
            QMessageBox.warning(self, '警告', '请先配置监控规则!')
            return
        
        if self.monitor_thread and self.monitor_thread.running:
            QMessageBox.information(self, '提示', '监控已经在运行中!')
            return
        
        # 转换配置格式
        monitor_config = {}
        for config_row in self.config:
            folder_name = config_row[0]
            thickness_upper = float(config_row[1])
            thickness_lower = float(config_row[2])
            width_upper = float(config_row[3])
            width_lower = float(config_row[4])
            thickness_margin = float(config_row[5])
            width_margin = float(config_row[6])
            
            # 计算基础值（简单取中间值）
            thickness_base = (thickness_upper + thickness_lower) / 2
            width_base = (width_upper + width_lower) / 2
            
            monitor_config[folder_name] = {
                'folder_name': folder_name,
                'thickness': {
                    'upper': thickness_upper,
                    'lower': thickness_lower,
                    'base': thickness_base,
                    'margin': thickness_margin
                },
                'width': {
                    'upper': width_upper,
                    'lower': width_lower,
                    'base': width_base,
                    'margin': width_margin
                }
            }
        
        if not monitor_config:
            QMessageBox.warning(self, '警告', '配置解析失败! 请检查配置格式!')
            return
        
        # 创建监控线程
        self.monitor_thread = MonitorThread(
            self.folder_input.text(),
            monitor_config
        )
        
        # 连接信号
        self.monitor_thread.log_signal.connect(self.show_log)
        self.monitor_thread.error_signal.connect(self.show_error)
        self.monitor_thread.main_log_signal.connect(self.show_log)  # 连接来自main.py的日志信号
        
        # 启动线程
        self.monitor_thread.start()
        
        # 修改按钮状态 - 允许运行时修改配置
        self.start_button.setEnabled(False)
        self.start_button.setText('监控运行中...')
        self.save_button.setEnabled(True)  # 允许运行时保存配置
        self.edit_button.setEnabled(True)  # 允许运行时修改监控路径
        
        QMessageBox.information(self, '成功', '监控已启动!')
    
    def show_log(self, message):
        """显示日志信息"""
        logger.info(message)
        
        # 更新日志显示
        current_text = self.log_display.text()
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        new_log = f"{timestamp} - {message}"
        
        if current_text:
            updated_text = f"{current_text}\n{new_log}"
        else:
            updated_text = new_log
        
        self.log_display.setText(updated_text)
        
        # 滚动到底部
        self.log_display.repaint()
        self.log_scroll.verticalScrollBar().setValue(
            self.log_scroll.verticalScrollBar().maximum()
        )
    
    def show_error(self, message):
        """显示错误信息"""
        logger.error(message)
        QMessageBox.critical(self, '错误', message)
    
    def clear_log(self):
        """清除日志显示"""
        self.log_display.setText('')
    
    def create_window_icon(self):
        """创建窗口图标（与托盘图标相同）"""
        # 创建默认图标（如果没有icon.ico文件）
        from PySide6.QtGui import QPixmap, QColor, QPainter
        
        # 创建一个简单的默认图标
        pixmap = QPixmap(16, 16)
        pixmap.fill(QColor(100, 150, 255))
        painter = QPainter(pixmap)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(2, 12, '监')
        painter.end()
        
        icon = QIcon(pixmap)
        
        # 尝试加载自定义图标（如果存在）
        if Path('icon.ico').exists():
            icon = QIcon('icon.ico')
        
        return icon
    
    def setup_tray(self):
        """设置托盘图标"""
        # 使用与窗口相同的图标
        icon = self.create_window_icon()
        self.tray_icon = QSystemTrayIcon(icon, self)
        
        # 创建托盘菜单
        tray_menu = QMenu()
        
        show_action = QAction('显示主窗口', self)
        show_action.triggered.connect(self.show)
        
        exit_action = QAction('退出程序', self)
        exit_action.triggered.connect(self.exit_program)
        
        tray_menu.addAction(show_action)
        tray_menu.addAction(exit_action)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.setToolTip('押出在线数据监控')
        self.tray_icon.show()
        self.tray_icon.activated.connect(self.tray_activated)
    
    def tray_activated(self, reason):
        """托盘图标被激活"""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show()
    
    def closeEvent(self, event):
        """关闭窗口事件"""
        if self.exiting:
            # 程序正在通过托盘退出，允许窗口关闭
            event.accept()
        else:
            # 正常的窗口关闭操作，隐藏到托盘
            event.ignore()
            self.hide()
            QMessageBox.information(
                self, '提示', '程序未关闭，已缩小到系统托盘!\n右键点击托盘图标可退出程序。'
            )
    
    def exit_program(self):
        """退出程序"""
        self.exiting = True  # 设置退出标志
        
        self.save_config()
        
        # 显示退出进度对话框
        progress_dialog = QDialog(self)
        progress_dialog.setWindowTitle('退出程序')
        progress_dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress_dialog.setFixedSize(350, 120)
        
        layout = QVBoxLayout(progress_dialog)
        
        progress_label = QLabel('正在停止后台任务...')
        layout.addWidget(progress_label)
        
        progress_bar = QProgressBar()
        progress_bar.setRange(0, 100)
        progress_bar.setValue(0)
        layout.addWidget(progress_bar)
        
        cancel_btn = QPushButton('强制退出')
        cancel_btn.clicked.connect(lambda: self._force_quit(progress_dialog))
        layout.addWidget(cancel_btn)
        
        progress_dialog.show()
        
        def do_cleanup():
            try:
                # 先停止线程池（工作线程）
                if self.monitor_thread and hasattr(self.monitor_thread, 'thread_pool'):
                    progress_label.setText('正在停止工作线程池...')
                    progress_bar.setValue(20)
                    QApplication.processEvents()
                    
                    self.monitor_thread.thread_pool.stop()
                    
                    progress_label.setText('正在等待工作线程结束...')
                    progress_bar.setValue(40)
                    QApplication.processEvents()
                    
                    self.monitor_thread.thread_pool.wait_for_completion(5)
                    progress_bar.setValue(50)
                
                # 再停止监控线程
                if self.monitor_thread and self.monitor_thread.running:
                    progress_label.setText('正在停止监控线程...')
                    progress_bar.setValue(60)
                    QApplication.processEvents()
                    
                    self.monitor_thread.stop()
                    
                    progress_label.setText('正在等待监控线程结束...')
                    progress_bar.setValue(80)
                    QApplication.processEvents()
                    
                    # 多次尝试等待线程结束
                    for i in range(10):
                        if not self.monitor_thread.isRunning():
                            break
                        self.monitor_thread.wait(500)
                    
                    progress_bar.setValue(100)
                
                progress_label.setText('清理完成，正在退出...')
                QApplication.processEvents()
                
                # 显示托盘通知
                self.tray_icon.showMessage(
                    '押出在线数据监控', 
                    '程序已正常退出!', 
                    QSystemTrayIcon.MessageIcon.Information, 
                    2000
                )
                
                QTimer.singleShot(300, lambda: self._do_quit(progress_dialog))
                
            except Exception as e:
                logger.error(f"退出时清理失败: {e}")
                self._force_quit(progress_dialog)
        
        QTimer.singleShot(100, do_cleanup)
    
    def _force_quit(self, dialog):
        """强制退出"""
        dialog.close()
        QApplication.quit()
        sys.exit(0)
    
    def _do_quit(self, dialog):
        """执行实际退出操作"""
        dialog.close()
        self.tray_icon.hide()
        QApplication.quit()
    
    def load_config(self):
        """加载配置"""
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    saved_config = json.load(f)
                
                # 加载监控路径
                if 'monitor_path' in saved_config:
                    self.folder_input.setText(saved_config['monitor_path'])
                    self.original_monitor_path = saved_config['monitor_path']
                
                # 加载配置规则
                if 'config' in saved_config:
                    self.config = saved_config['config']
                    # 清空表格
                    self.config_table.setRowCount(0)
                    # 填充表格
                    for row_data in self.config:
                        row = self.config_table.rowCount()
                        self.config_table.insertRow(row)
                        for col, data in enumerate(row_data):
                            self.config_table.setItem(row, col, QTableWidgetItem(data))
                    
                        # 添加删除按钮
                        delete_btn = QPushButton('删除')
                        delete_btn.clicked.connect(lambda checked, r=row: self.delete_config_row(r))
                        self.config_table.setCellWidget(row, 7, delete_btn)
                        
                        # 添加单独生成按钮
                        generate_btn = QPushButton('单独生成')
                        generate_btn.clicked.connect(lambda checked, r=row: self.generate_separately(r))
                        self.config_table.setCellWidget(row, 8, generate_btn)
            except Exception as e:
                logger.error(f"加载配置失败: {e}")
                QMessageBox.warning(self, '警告', '加载配置失败! 请检查配置文件。')
    
    def save_config(self):
        """保存配置"""
        try:
            config_data = {
                'monitor_path': self.folder_input.text(),
                'config': self.config
            }
            
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(config_data, f, ensure_ascii=False, indent=2)
            
            logger.info('配置已保存')
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
            QMessageBox.warning(self, '警告', '保存配置失败!')

if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # 窗口关闭时不退出应用
    
    # 设置应用程序图标（确保任务栏图标一致）
    from PySide6.QtGui import QPixmap, QColor, QPainter, QIcon
    from pathlib import Path
    
    # 创建图标（与窗口和托盘相同）
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor(100, 150, 255))
    painter = QPainter(pixmap)
    painter.setPen(QColor(255, 255, 255))
    painter.drawText(2, 12, '监')
    painter.end()
    
    app_icon = QIcon(pixmap)
    
    # 尝试加载自定义图标（如果存在）
    if Path('icon.ico').exists():
        app_icon = QIcon('icon.ico')
    
    app.setWindowIcon(app_icon)
    
    # 创建主窗口
    window = MainWindow()
    window.show()
    
    sys.exit(app.exec())
