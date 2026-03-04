import os
import time
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')
import threading
import queue
from datetime import datetime
import shutil
import json
from pathlib import Path
import logging
import copy

# 配置matplotlib使用中文支持的字体
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 全局标识：是否运行在GUI模式
is_gui_mode = False

class ThreadSafeTaskQueue:
    """线程安全的任务队列"""
    
    def __init__(self):
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._processed_count = 0
        self._total_count = 0
        self._results = []
        self._callbacks = {}
        self._failed_count = 0
        self._completed_count = 0
    
    def put(self, task_type, data, callback=None):
        """添加任务到队列"""
        task = {'type': task_type, 'data': data}
        self._queue.put(task)
        
        if callback:
            task_id = id(task)
            self._callbacks[task_id] = callback
        
        with self._lock:
            self._total_count += 1
    
    def get(self, timeout=None):
        """从队列获取任务"""
        return self._queue.get(timeout=timeout)
    
    def task_done(self):
        """标记任务完成"""
        self._queue.task_done()
        
        with self._lock:
            self._processed_count += 1
    
    def get_progress(self):
        """获取处理进度"""
        with self._lock:
            return self._processed_count, self._total_count
    
    def add_result(self, result):
        """添加处理结果"""
        with self._lock:
            self._results.append(result)
    
    def get_results(self):
        """获取所有结果"""
        with self._lock:
            return self._results.copy()
    
    def increment_completed(self):
        """增加完成计数"""
        with self._lock:
            self._completed_count += 1
    
    def increment_failed(self):
        """增加失败计数"""
        with self._lock:
            self._failed_count += 1
    
    def get_stats(self):
        """获取统计信息"""
        with self._lock:
            return {
                'processed': self._processed_count,
                'total': self._total_count,
                'completed': self._completed_count,
                'failed': self._failed_count
            }
    
    def clear(self):
        """清空队列"""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        
        with self._lock:
            self._processed_count = 0
            self._total_count = 0
            self._results.clear()
            self._callbacks.clear()
            self._failed_count = 0
            self._completed_count = 0


class ThreadPoolWorker(threading.Thread):
    """线程池工作线程"""
    
    def __init__(self, task_queue, worker_id, config=None):
        super().__init__(daemon=True)
        self.task_queue = task_queue
        self.worker_id = worker_id
        self.config = config
        self.processed_files = set()
        self.file_list_path = Path('processed_files.json')
        self.running = True
        
        # 加载已处理文件
        self.load_processed_files()
    
    def load_processed_files(self):
        """加载已处理文件列表"""
        try:
            if self.file_list_path.exists():
                with open(self.file_list_path, 'r', encoding='utf-8') as f:
                    self.processed_files = set(json.load(f))
        except Exception as e:
            logger.error(f"工作线程{self.worker_id}加载已处理文件列表失败: {e}")
            self.processed_files = set()
    
    def save_processed_file(self, file_path):
        """保存已处理文件"""
        self.processed_files.add(str(file_path))
        try:
            with open(self.file_list_path, 'w', encoding='utf-8') as f:
                json.dump(list(self.processed_files), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存已处理文件列表失败: {e}")
    
    def run(self):
        """主工作循环"""
        logger.info(f"工作线程 {self.worker_id} 启动")
        
        while self.running:
            try:
                task = self.task_queue.get(timeout=0.1)
                
                if task is None:
                    break
                
                task_type = task['type']
                data = task['data']
                callback = None
                
                task_id = id(task)
                if task_id in self.task_queue._callbacks:
                    callback = self.task_queue._callbacks.pop(task_id)
                
                result = self.process_task(task_type, data)
                
                self.task_queue.add_result(result)
                self.task_queue.task_done()
                
                if result.get('success', False):
                    self.task_queue.increment_completed()
                else:
                    self.task_queue.increment_failed()
                
                if callback:
                    try:
                        callback(result)
                    except Exception as e:
                        logger.error(f"回调函数执行失败: {e}")
                
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"工作线程 {self.worker_id} 处理任务时出错: {e}")
        
        logger.info(f"工作线程 {self.worker_id} 停止")
    
    def process_task(self, task_type, data):
        """处理单个任务"""
        try:
            if task_type == 'process_csv':
                return self._process_csv_file(data)
            elif task_type == 'generate_chart':
                return self._generate_chart(data)
            else:
                return {'success': False, 'error': f'未知任务类型: {task_type}'}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _process_csv_file(self, data):
        """处理CSV文件"""
        csv_file = Path(data['csv_file'])
        chart_config = data['chart_config']
        
        if not csv_file.exists():
            return {'success': False, 'error': f'文件不存在: {csv_file}', 'file': str(csv_file)}
        
        try:
            # 创建图表文件夹
            parent_folder = csv_file.parent.name
            chart_folder_name = f"{parent_folder}chart"
            chart_folder = csv_file.parent.parent / chart_folder_name
            chart_folder.mkdir(parents=True, exist_ok=True)
            
            # 生成厚度和宽度图表
            thickness_success = self._generate_chart({
                'csv_file': csv_file,
                'chart_config': chart_config,
                'chart_folder': chart_folder,
                'spec_key': 'thickness'
            })
            
            width_success = self._generate_chart({
                'csv_file': csv_file,
                'chart_config': chart_config,
                'chart_folder': chart_folder,
                'spec_key': 'width'
            })
            
            if thickness_success['success'] or width_success['success']:
                self.save_processed_file(csv_file)
                return {
                    'success': True, 
                    'message': f'成功处理文件: {csv_file}',
                    'file': str(csv_file),
                    'thickness_success': thickness_success['success'],
                    'width_success': width_success['success']
                }
            else:
                return {
                    'success': False, 
                    'error': f'处理文件失败: {csv_file}',
                    'file': str(csv_file)
                }
        
        except Exception as e:
            logger.error(f"处理CSV文件失败: {csv_file}, 错误: {e}")
            return {'success': False, 'error': str(e), 'file': str(csv_file)}
    
    def _generate_chart(self, data):
        """生成图表"""
        csv_file = Path(data['csv_file'])
        chart_config = data['chart_config']
        chart_folder = Path(data['chart_folder'])
        spec_key = data['spec_key']
        
        try:
            # 生成目标图片文件名
            csv_name = csv_file.stem
            chart_filename = f"{csv_name}_{spec_key}.png"
            chart_path = chart_folder / chart_filename
            
            # 检查图片是否已存在
            if chart_path.exists():
                logger.info(f"图片已存在，跳过生成: {chart_path}")
                return {'success': True, 'path': str(chart_path), 'skipped': True}
            
            # 读取CSV文件
            encodings = ['utf-8', 'gbk', 'gb2312', 'ansi']
            df = None
            for encoding in encodings:
                try:
                    df = pd.read_csv(csv_file, encoding=encoding)
                    break
                except UnicodeDecodeError:
                    continue
            
            if df is None:
                return {'success': False, 'error': '无法读取文件编码'}
            
            # 检查必需的列
            required_columns = ['Length', spec_key.capitalize()]
            if not all(col in df.columns for col in required_columns):
                return {'success': False, 'error': f'缺少必需列: {required_columns}'}
            
            # 获取数据
            x_data = df['Length']
            y_data = df[spec_key.capitalize()]
            
            # 过滤无效数据
            valid_mask = (y_data > 0) & (x_data > 0)
            x_data = x_data[valid_mask]
            y_data = y_data[valid_mask]
            
            if len(x_data) == 0:
                return {'success': False, 'error': '没有有效数据'}
            
            # 获取规格限制
            spec = chart_config[spec_key]
            upper_limit = spec['upper']
            lower_limit = spec['lower']
            margin = spec['margin']
            
            # 计算图表范围
            y_min = lower_limit - margin
            y_max = upper_limit + margin
            
            # 创建图表
            plt.figure(figsize=(12, 6))
            plt.plot(x_data, y_data, 'b-', linewidth=2, label=spec_key.capitalize())
            plt.axhline(y=upper_limit, color='r', linestyle='--', linewidth=2, 
                       label=f'Upper Limit ({upper_limit:.5f})')
            plt.axhline(y=lower_limit, color='r', linestyle='--', linewidth=2, 
                       label=f'Lower Limit ({lower_limit:.5f})')
            
            # 计算CPK值
            mean_val = y_data.mean()
            std_val = y_data.std()
            
            if std_val > 0:
                cpk_upper = (upper_limit - mean_val) / (3 * std_val)
                cpk_lower = (mean_val - lower_limit) / (3 * std_val)
                cpk = min(cpk_upper, cpk_lower)
            else:
                cpk = 0.0
            
            # 设置图表属性
            plt.xlabel('Length', fontsize=12)
            plt.ylabel(spec_key.capitalize(), fontsize=12)
            plt.title(f'{csv_name} - {spec_key.capitalize()} Chart', fontsize=14)
            plt.legend(loc='best')
            plt.grid(True, alpha=0.3)
            plt.ylim(y_min, y_max)
            
            # 显示CPK值
            plt.text(0.95, 0.95, f'CPK: {cpk:.3f}', 
                     transform=plt.gca().transAxes, 
                     fontsize=12, 
                     verticalalignment='top', 
                     horizontalalignment='right', 
                     bbox=dict(boxstyle='round,pad=0.5', facecolor='yellow', alpha=0.5))
            
            # 保存图表
            plt.tight_layout()
            plt.savefig(chart_path, dpi=150)
            plt.close()
            
            logger.info(f"工作线程 {self.worker_id} 保存图表: {chart_path}")
            return {'success': True, 'path': str(chart_path)}
        
        except Exception as e:
            logger.error(f"生成图表失败: {csv_file}, 错误: {e}")
            plt.close('all')
            return {'success': False, 'error': str(e)}
    
    def _process_csv_file(self, data):
        """处理CSV文件"""
        csv_file = Path(data['csv_file'])
        chart_config = data['chart_config']
        
        if not csv_file.exists():
            return {'success': False, 'error': f'文件不存在: {csv_file}', 'file': str(csv_file)}
        
        try:
            parent_folder = csv_file.parent.name
            chart_folder_name = f"{parent_folder}chart"
            chart_folder = csv_file.parent.parent / chart_folder_name
            chart_folder.mkdir(parents=True, exist_ok=True)
            
            thickness_success = self._generate_chart({
                'csv_file': csv_file,
                'chart_config': chart_config,
                'chart_folder': chart_folder,
                'spec_key': 'thickness'
            })
            
            width_success = self._generate_chart({
                'csv_file': csv_file,
                'chart_config': chart_config,
                'chart_folder': chart_folder,
                'spec_key': 'width'
            })
            
            if thickness_success['success'] or width_success['success']:
                self.save_processed_file(csv_file)
                return {
                    'success': True, 
                    'message': f'成功处理文件: {csv_file}',
                    'file': str(csv_file),
                    'thickness_success': thickness_success['success'],
                    'width_success': width_success['success']
                }
            else:
                return {
                    'success': False, 
                    'error': f'处理文件失败: {csv_file}',
                    'file': str(csv_file)
                }
        
        except Exception as e:
            logger.error(f"处理CSV文件失败: {csv_file}, 错误: {e}")
            return {'success': False, 'error': str(e), 'file': str(csv_file)}
    
    def _generate_chart(self, data):
        """生成图表"""
        csv_file = Path(data['csv_file'])
        chart_config = data['chart_config']
        chart_folder = Path(data['chart_folder'])
        spec_key = data['spec_key']
        
        try:
            csv_name = csv_file.stem
            chart_filename = f"{csv_name}_{spec_key}.png"
            chart_path = chart_folder / chart_filename
            
            if chart_path.exists():
                logger.info(f"图片已存在，跳过生成: {chart_path}")
                return {'success': True, 'path': str(chart_path), 'skipped': True}
            
            encodings = ['utf-8', 'gbk', 'gb2312', 'ansi']
            df = None
            for encoding in encodings:
                try:
                    df = pd.read_csv(csv_file, encoding=encoding)
                    break
                except UnicodeDecodeError:
                    continue
            
            if df is None:
                return {'success': False, 'error': '无法读取文件编码'}
            
            required_columns = ['Length', spec_key.capitalize()]
            if not all(col in df.columns for col in required_columns):
                return {'success': False, 'error': f'缺少必需列: {required_columns}'}
            
            x_data = df['Length']
            y_data = df[spec_key.capitalize()]
            
            valid_mask = (y_data > 0) & (x_data > 0)
            x_data = x_data[valid_mask]
            y_data = y_data[valid_mask]
            
            if len(x_data) == 0:
                return {'success': False, 'error': '没有有效数据'}
            
            spec = chart_config[spec_key]
            upper_limit = spec['upper']
            lower_limit = spec['lower']
            margin = spec['margin']
            
            y_min = lower_limit - margin
            y_max = upper_limit + margin
            
            plt.figure(figsize=(12, 6))
            plt.plot(x_data, y_data, 'b-', linewidth=2, label=spec_key.capitalize())
            plt.axhline(y=upper_limit, color='r', linestyle='--', linewidth=2, 
                       label=f'Upper Limit ({upper_limit:.5f})')
            plt.axhline(y=lower_limit, color='r', linestyle='--', linewidth=2, 
                       label=f'Lower Limit ({lower_limit:.5f})')
            
            mean_val = y_data.mean()
            std_val = y_data.std()
            
            if std_val > 0:
                cpk_upper = (upper_limit - mean_val) / (3 * std_val)
                cpk_lower = (mean_val - lower_limit) / (3 * std_val)
                cpk = min(cpk_upper, cpk_lower)
            else:
                cpk = 0.0
            
            plt.xlabel('Length', fontsize=12)
            plt.ylabel(spec_key.capitalize(), fontsize=12)
            plt.title(f'{csv_name} - {spec_key.capitalize()} Chart', fontsize=14)
            plt.legend(loc='best')
            plt.grid(True, alpha=0.3)
            plt.ylim(y_min, y_max)
            
            plt.text(0.95, 0.95, f'CPK: {cpk:.3f}', 
                     transform=plt.gca().transAxes, 
                     fontsize=12, 
                     verticalalignment='top', 
                     horizontalalignment='right', 
                     bbox=dict(boxstyle='round,pad=0.5', facecolor='yellow', alpha=0.5))
            
            plt.tight_layout()
            plt.savefig(chart_path, dpi=150)
            plt.close()
            
            logger.info(f"工作线程 {self.worker_id} 保存图表: {chart_path}")
            return {'success': True, 'path': str(chart_path)}
        
        except Exception as e:
            logger.error(f"生成图表失败: {csv_file}, 错误: {e}")
            plt.close('all')
            return {'success': False, 'error': str(e)}
    
    def stop(self):
        """停止工作线程"""
        self.running = False


class ThreadPoolManager:
    """线程池管理器"""
    
    def __init__(self, max_workers=None, config=None):
        """
        初始化线程池
        
        Args:
            max_workers: 最大工作线程数，默认为CPU核心数
            config: 图表配置
        """
        self.max_workers = max_workers or os.cpu_count() or 4
        self.config = config or {}
        self.task_queue = ThreadSafeTaskQueue()
        self.workers = []
        self.running = False
        self.lock = threading.Lock()
        
        # 创建工作线程
        self._create_workers()
    
    def _create_workers(self):
        """创建工作线程"""
        self.workers = []
        for i in range(self.max_workers):
            worker = ThreadPoolWorker(self.task_queue, i + 1, self.config)
            self.workers.append(worker)
    
    def set_config(self, config):
        """设置配置"""
        with self.lock:
            self.config = config
            for worker in self.workers:
                worker.config = config
    
    def start(self):
        """启动线程池"""
        if self.running:
            return
        
        self.running = True
        self.task_queue.clear()
        
        for worker in self.workers:
            worker.running = True
            worker.config = self.config
            worker.start()
        
        logger.info(f"线程池启动，包含 {self.max_workers} 个工作线程")
    
    def stop(self):
        """停止线程池"""
        self.running = False
        
        # 发送终止信号给所有工作线程
        for worker in self.workers:
            worker.running = False
            self.task_queue.put(None, None)  # 发送终止信号
        
        # 等待所有线程结束
        for worker in self.workers:
            if worker.is_alive():
                worker.join(timeout=2.0)
        
        logger.info("线程池已停止")
    
    def submit_task(self, task_type, data, callback=None):
        """提交任务"""
        if not self.running:
            self.start()
        
        self.task_queue.put(task_type, data, callback)
    
    def submit_csv_files(self, csv_files, chart_config, callback=None):
        """提交多个CSV文件处理任务"""
        for csv_file in csv_files:
            self.submit_task('process_csv', {
                'csv_file': str(csv_file),
                'chart_config': chart_config
            }, callback)
    
    def wait_for_completion(self, timeout=None):
        """等待所有任务完成"""
        start_time = time.time()
        while self.task_queue.get_progress()[1] > 0:
            if timeout and (time.time() - start_time) > timeout:
                logger.warning("等待任务完成超时")
                break
            time.sleep(0.1)
    
    def get_progress(self):
        """获取处理进度"""
        return self.task_queue.get_progress()
    
    def get_stats(self):
        """获取统计信息"""
        return self.task_queue.get_stats()
    
    def get_results(self):
        """获取所有处理结果"""
        return self.task_queue.get_results()


class FolderMonitor:
    def __init__(self, root_folder, check_interval=10):
        """初始化文件夹监控器"""
        self.root_folder = Path(root_folder)
        self.check_interval = check_interval
        self.processed_files = set()
        self.running = False
        self.config = {}
        self.file_list_path = Path('processed_files.json')
        self.thread_pool = ThreadPoolManager(max_workers=4)
        
        self.root_folder.mkdir(parents=True, exist_ok=True)
        self.load_processed_files()
        
        logger.info(f"初始化监控器，监控路径: {self.root_folder}")
    
    def parse_config_line(self, line):
        """解析配置行"""
        try:
            parts = line.strip().split()
            if len(parts) != 5:
                raise ValueError(f"配置行格式错误")
            
            folder_name = parts[0]
            
            # 解析厚度规格
            thickness_spec = parts[1]
            thickness_base = float(thickness_spec.split('+')[0])
            thickness_up_offset = float(thickness_spec.split('+')[1].split('/')[0])
            thickness_down_offset = float(thickness_spec.split('/')[1])
            thickness_upper = thickness_base + thickness_up_offset
            thickness_lower = thickness_base + thickness_down_offset
            
            # 解析宽度规格
            width_spec = parts[2]
            width_base = float(width_spec.split('+')[0])
            width_up_offset = float(width_spec.split('+')[1].split('/')[0])
            width_down_offset = float(width_spec.split('/')[1])
            width_upper = width_base + width_up_offset
            width_lower = width_base + width_down_offset
            
            thickness_margin = float(parts[3])
            width_margin = float(parts[4])
            
            return {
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
        except Exception as e:
            logger.error(f"解析配置行失败: {line}, 错误: {e}")
            return None
    
    def read_config(self, config_path):
        """读取配置文件"""
        config = {}
        try:
            if not config_path.exists():
                logger.warning(f"配置文件不存在: {config_path}")
                return config
            
            with open(config_path, 'r', encoding='utf-8') as f:
                for line_num, line in enumerate(f, 1):
                    if line.strip() and not line.startswith('#'):
                        parsed = self.parse_config_line(line)
                        if parsed:
                            config[parsed['folder_name']] = parsed
            
        except Exception as e:
            logger.error(f"读取配置文件失败: {config_path}, 错误: {e}")
        
        return config
    
    def find_new_csv_files(self, folder_path):
        """查找新CSV文件"""
        new_files = []
        
        try:
            if not folder_path.exists():
                return new_files
            
            for file_path in folder_path.rglob('*.csv'):
                file_path_str = str(file_path)
                if file_path_str not in self.processed_files:
                    new_files.append(file_path)
                    self.processed_files.add(file_path_str)
                    logger.info(f"发现新文件: {file_path}")
        
        except Exception as e:
            logger.error(f"查找文件失败: {folder_path}, 错误: {e}")
        
        return new_files
    
    def process_csv_file(self, csv_file):
        """处理CSV文件（单线程版本，保留兼容性）"""
        try:
            parent_folder = csv_file.parent.name
            
            if parent_folder not in self.config:
                logger.warning(f"未找到文件夹 {parent_folder} 的配置")
                return
            
            chart_config = self.config[parent_folder]
            
            chart_folder_name = f"{parent_folder}chart"
            chart_folder = csv_file.parent.parent / chart_folder_name
            chart_folder.mkdir(parents=True, exist_ok=True)
            
            # 使用线程池处理
            self.thread_pool.submit_csv_files([csv_file], chart_config)
            
        except Exception as e:
            logger.error(f"处理文件失败: {csv_file}, 错误: {e}")
    
    def process_folder(self, folder_path):
        """处理文件夹"""
        try:
            folder_name = folder_path.name
            new_csv_files = self.find_new_csv_files(folder_path)
            
            if new_csv_files and folder_name in self.config:
                self.thread_pool.submit_csv_files(new_csv_files, self.config[folder_name])
        
        except Exception as e:
            logger.error(f"处理文件夹失败: {folder_path}, 错误: {e}")
    
    def scan_all_folders(self):
        """扫描所有文件夹"""
        try:
            for item in self.root_folder.iterdir():
                if item.is_dir():
                    self.process_folder(item)
                    
        except Exception as e:
            logger.error(f"扫描文件夹失败: {e}")
    
    def load_all_configs(self):
        """加载所有配置"""
        self.config = {}
        
        try:
            config_file = self.root_folder / 'config.txt'
            if config_file.exists():
                self.config = self.read_config(config_file)
                logger.info(f"成功加载 {len(self.config)} 个配置")
        
        except Exception as e:
            logger.error(f"加载配置失败: {e}")
    
    def create_chart(self, csv_file, chart_config, chart_folder, spec_key):
        """生成图表（供GUI调用）"""
        try:
            csv_path = Path(csv_file)
            target_folder = Path(chart_folder)
            target_folder.mkdir(parents=True, exist_ok=True)
            
            result = self.thread_pool.workers[0]._generate_chart({
                'csv_file': str(csv_path),
                'chart_config': chart_config,
                'chart_folder': str(target_folder),
                'spec_key': spec_key
            })
            
            if result.get('success', False):
                self.save_processed_file(csv_path)
            
            return result.get('success', False)
        except Exception as e:
            logger.error(f"create_chart失败: {e}")
            return False
    
    def start_monitoring(self):
        """开始监控"""
        self.load_all_configs()
        self.thread_pool.start()
    
    def stop_monitoring(self):
        """停止监控"""
        self.thread_pool.stop()
        self.save_processed_files()
    
    def save_processed_file(self, file_path):
        """保存单个已处理文件"""
        self.processed_files.add(str(file_path))
        try:
            with open(self.file_list_path, 'w', encoding='utf-8') as f:
                json.dump(list(self.processed_files), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存已处理文件列表失败: {e}")
    
    def save_processed_files(self):
        """保存已处理文件列表"""
        try:
            with open(self.file_list_path, 'w', encoding='utf-8') as f:
                json.dump(list(self.processed_files), f, ensure_ascii=False, indent=2)
            logger.info(f"已保存 {len(self.processed_files)} 个已处理文件记录")
        except Exception as e:
            logger.error(f"保存已处理文件列表失败: {e}")
    
    def load_processed_files(self):
        """加载已处理文件列表"""
        try:
            if self.file_list_path.exists():
                with open(self.file_list_path, 'r', encoding='utf-8') as f:
                    self.processed_files = set(json.load(f))
                logger.info(f"已加载 {len(self.processed_files)} 个已处理文件记录")
        except Exception as e:
            logger.error(f"加载已处理文件列表失败: {e}")
            self.processed_files = set()
    
    def run(self):
        """主监控循环"""
        self.start_monitoring()
        
        try:
            while self.running:
                self.scan_all_folders()
                
                # 等待检查间隔
                for _ in range(self.check_interval):
                    if not self.running:
                        break
                    time.sleep(1)
        
        except Exception as e:
            logger.error(f"监控出错: {e}")
        finally:
            self.stop_monitoring()
    
    def run_in_background(self):
        """后台运行监控"""
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        return thread


def create_test_environment():
    """
    创建测试环境和测试文件
    """
    # 创建根文件夹
    root_folder = Path("test_monitor")
    root_folder.mkdir(exist_ok=True)
    
    # 创建测试子文件夹结构
    test_folder = root_folder / "TestDevice"
    test_folder.mkdir(exist_ok=True)
    
    # 创建配置文件夹
    device_folder = test_folder / "LYHS32F02D010"
    device_folder.mkdir(exist_ok=True)
    
    # 创建配置文件
    config_content = "LYHS32F02D010 0.02874+0.00078/-0.00039 0.04685+0.00078/-0.00039 0.004 0.005\n"
    config_file = root_folder / "config.txt"
    config_file.write_text(config_content)
    
    # 创建测试CSV数据
    test_csv_content = """Length,Thickness,Width
0,0.0288,0.0469
1,0.0287,0.0468
2,0.0289,0.0470
3,0.0286,0.0467
4,0.0290,0.0471
5,0.0285,0.0466
6,0.0291,0.0472
7,0.0284,0.0465
8,0.0292,0.0473
9,0.0283,0.0464
10,0.0293,0.0474"""
    
    test_csv_file = device_folder / "test_data.csv"
    test_csv_file.write_text(test_csv_content)
    
    print(f"测试环境已创建:")
    print(f"  根文件夹: {root_folder}")
    print(f"  配置文件: {config_file}")
    print(f"  测试CSV文件: {test_csv_file}")
    
    return root_folder


def main():
    """
    主函数
    """
    print("=" * 60)
    print("文件夹监控服务")
    print("=" * 60)
    
    # 选择模式
    print("\n请选择运行模式:")
    print("1. 创建测试环境并运行")
    print("2. 使用现有文件夹运行")
    print("3. 退出")
    
    choice = input("\n请输入选择 (1-3): ").strip()
    
    if choice == "1":
        # 创建测试环境
        root_folder = create_test_environment()
        
        # 创建监控器
        monitor = FolderMonitor(root_folder, check_interval=10)
        
        # 先处理一次现有的文件
        print("\n正在处理现有文件...")
        monitor.load_all_configs()  # 确保先加载配置
        monitor.scan_all_folders()
        
        # 开始监控
        print("\n开始监控文件夹...")
        print("按 Ctrl+C 停止监控")
        monitor.run()
        
    elif choice == "2":
        # 使用现有文件夹
        folder_path = input("请输入要监控的文件夹路径: ").strip()
        
        if not os.path.exists(folder_path):
            print(f"错误: 文件夹 {folder_path} 不存在")
            return
        
        # 创建监控器
        monitor = FolderMonitor(folder_path, check_interval=10)
        
        # 先处理一次现有的文件
        print("\n正在处理现有文件...")
        monitor.load_all_configs()  # 确保先加载配置
        monitor.scan_all_folders()
        
        # 开始监控
        print("\n开始监控文件夹...")
        print("按 Ctrl+C 停止监控")
        monitor.run()
        
    elif choice == "3":
        print("退出程序")
        return
    else:
        print("无效的选择")


if __name__ == "__main__":
    # 安装依赖
    required_packages = ['pandas', 'matplotlib']
    
    print("检查依赖包...")
    import subprocess
    import sys
    
    for package in required_packages:
        try:
            __import__(package.replace('-', '_'))
            print(f"✓ {package} 已安装")
        except ImportError:
            print(f"正在安装 {package}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", package])
    
    print("\n" + "=" * 60)
    print("所有依赖包已准备就绪")
    print("=" * 60 + "\n")
    
    # 运行主程序
    main()