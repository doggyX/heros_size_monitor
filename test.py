#!/usr/bin/env python3
"""
脚本功能：检查CSV源文件和生成的图片文件对应关系
要求：每个CSV文件应该生成2个图片文件
图片命名规则：在CSV文件名基础上加上后缀
"""

import os
import argparse
from pathlib import Path
from typing import Dict, List, Set, Tuple
import pandas as pd


class FileChecker:
    def __init__(self, csv_dir: str, img_dir: str, img_suffixes: List[str] = None):
        """
        初始化文件检查器
        
        Args:
            csv_dir: CSV文件目录
            img_dir: 图片文件目录
            img_suffixes: 图片文件后缀列表，默认为['_chart1.png', '_chart2.png']
        """
        self.csv_dir = Path(csv_dir)
        self.img_dir = Path(img_dir)
        
        # 默认图片后缀
        if img_suffixes is None:
            self.img_suffixes = ['_chart1.png', '_chart2.png']
        else:
            self.img_suffixes = img_suffixes
        
        # 支持的图片格式
        self.img_formats = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.svg'}
        
    def validate_directories(self):
        """验证目录是否存在"""
        if not self.csv_dir.exists():
            raise FileNotFoundError(f"CSV目录不存在: {self.csv_dir}")
        if not self.img_dir.exists():
            raise FileNotFoundError(f"图片目录不存在: {self.img_dir}")
    
    def get_csv_files(self) -> Dict[str, Path]:
        """获取所有CSV文件"""
        csv_files = {}
        for file_path in self.csv_dir.glob("**/*.csv"):
            # 获取文件名（不带扩展名）
            name_without_ext = file_path.stem
            csv_files[name_without_ext] = file_path
        return csv_files
    
    def get_image_files(self) -> Dict[str, List[Path]]:
        """获取所有图片文件并按基础名分组"""
        image_groups = {}
        
        for file_path in self.img_dir.glob("**/*"):
            if file_path.suffix.lower() in self.img_formats:
                # 尝试匹配各种后缀模式
                filename = file_path.stem
                matched = False
                
                for suffix in self.img_suffixes:
                    if filename.endswith(suffix.replace(file_path.suffix, '')):
                        base_name = filename[:-len(suffix.replace(file_path.suffix, ''))]
                        if base_name not in image_groups:
                            image_groups[base_name] = []
                        image_groups[base_name].append(file_path)
                        matched = True
                        break
                
                # 如果没有匹配到预设后缀，尝试通用匹配
                if not matched:
                    # 查找常见的分隔符
                    for separator in ['_', '-', '.']:
                        if separator in filename:
                            parts = filename.rsplit(separator, 1)
                            if len(parts) == 2:
                                base_name = parts[0]
                                if base_name not in image_groups:
                                    image_groups[base_name] = []
                                image_groups[base_name].append(file_path)
                                matched = True
                                break
                
                # 如果还是没匹配到，将整个文件名作为基础名
                if not matched:
                    if filename not in image_groups:
                        image_groups[filename] = []
                    image_groups[filename].append(file_path)
        
        return image_groups
    
    def check_missing_files(self) -> Dict[str, Dict]:
        """
        检查缺少的文件
        
        Returns:
            包含详细检查结果的字典
        """
        csv_files = self.get_csv_files()
        image_groups = self.get_image_files()
        
        results = {
            'missing_images': {},  # 缺少图片的CSV文件
            'complete_files': {},  # 完整的文件对
            'extra_images': {},    # 多余的图片文件（没有对应的CSV）
            'statistics': {        # 统计信息
                'total_csv': len(csv_files),
                'expected_images': len(csv_files) * len(self.img_suffixes),
                'actual_images': sum(len(imgs) for imgs in image_groups.values()),
                'complete_pairs': 0,
                'incomplete_pairs': 0,
            }
        }
        
        # 检查每个CSV文件对应的图片
        for csv_name, csv_path in csv_files.items():
            if csv_name in image_groups:
                expected_count = len(self.img_suffixes)
                actual_count = len(image_groups[csv_name])
                
                if actual_count >= expected_count:
                    # 文件完整
                    results['complete_files'][csv_name] = {
                        'csv_path': csv_path,
                        'image_files': image_groups[csv_name],
                        'actual_count': actual_count,
                        'status': 'complete'
                    }
                    results['statistics']['complete_pairs'] += 1
                else:
                    # 缺少图片
                    missing_suffixes = self._find_missing_suffixes(csv_name, image_groups[csv_name])
                    results['missing_images'][csv_name] = {
                        'csv_path': csv_path,
                        'image_files': image_groups[csv_name],
                        'actual_count': actual_count,
                        'expected_count': expected_count,
                        'missing_suffixes': missing_suffixes,
                        'status': 'incomplete'
                    }
                    results['statistics']['incomplete_pairs'] += 1
            else:
                # 完全没有对应的图片
                results['missing_images'][csv_name] = {
                    'csv_path': csv_path,
                    'image_files': [],
                    'actual_count': 0,
                    'expected_count': len(self.img_suffixes),
                    'missing_suffixes': self.img_suffixes,
                    'status': 'no_images'
                }
                results['statistics']['incomplete_pairs'] += 1
        
        # 找出没有对应CSV的图片文件
        for img_name, img_paths in image_groups.items():
            if img_name not in csv_files:
                results['extra_images'][img_name] = {
                    'image_files': img_paths,
                    'count': len(img_paths),
                    'status': 'no_csv'
                }
        
        return results
    
    def _find_missing_suffixes(self, base_name: str, image_files: List[Path]) -> List[str]:
        """找出缺少的后缀"""
        found_suffixes = []
        for img_file in image_files:
            img_name = img_file.stem
            if img_name.startswith(base_name):
                suffix = img_name[len(base_name):]
                found_suffixes.append(suffix + img_file.suffix)
        
        missing = []
        for expected_suffix in self.img_suffixes:
            if expected_suffix not in found_suffixes:
                # 尝试不同的大小写和格式
                suffix_variations = [
                    expected_suffix,
                    expected_suffix.lower(),
                    expected_suffix.upper(),
                    expected_suffix.replace('_', '-'),
                    expected_suffix.replace('_', '.'),
                ]
                
                if not any(var in found_suffixes for var in suffix_variations):
                    missing.append(expected_suffix)
        
        return missing
    
    def generate_report(self, results: Dict) -> str:
        """生成检查报告"""
        report_lines = []
        report_lines.append("=" * 60)
        report_lines.append("文件完整性检查报告")
        report_lines.append("=" * 60)
        
        # 统计信息
        stats = results['statistics']
        report_lines.append(f"\n📊 统计信息:")
        report_lines.append(f"  CSV文件总数: {stats['total_csv']}")
        report_lines.append(f"  预期图片数: {stats['expected_images']}")
        report_lines.append(f"  实际图片数: {stats['actual_images']}")
        report_lines.append(f"  完整文件对: {stats['complete_pairs']}")
        report_lines.append(f"  不完整文件对: {stats['incomplete_pairs']}")
        
        missing_rate = (stats['expected_images'] - stats['actual_images']) / max(stats['expected_images'], 1) * 100
        report_lines.append(f"  缺失比例: {missing_rate:.1f}%")
        
        # 缺失图片的CSV文件
        if results['missing_images']:
            report_lines.append(f"\n❌ 缺失图片的文件 ({len(results['missing_images'])}个):")
            for csv_name, info in results['missing_images'].items():
                report_lines.append(f"\n  📄 CSV: {csv_name}")
                report_lines.append(f"    路径: {info['csv_path']}")
                report_lines.append(f"    现有图片: {info['actual_count']}/{info['expected_count']}")
                
                if info['image_files']:
                    report_lines.append("    现有图片文件:")
                    for img in info['image_files']:
                        report_lines.append(f"      - {img.name}")
                
                if info['missing_suffixes']:
                    report_lines.append("    缺失的图片后缀:")
                    for suffix in info['missing_suffixes']:
                        report_lines.append(f"      - {csv_name}{suffix}")
        
        # 完整的文件对
        if results['complete_files']:
            report_lines.append(f"\n✅ 完整的文件对 ({len(results['complete_files'])}个):")
            for csv_name, info in results['complete_files'].items():
                report_lines.append(f"  ✓ {csv_name} - {info['actual_count']}个图片")
        
        # 多余的图片文件
        if results['extra_images']:
            report_lines.append(f"\n⚠️  没有对应CSV的图片文件 ({len(results['extra_images'])}个):")
            for img_name, info in results['extra_images'].items():
                report_lines.append(f"\n  📷 {img_name} ({info['count']}个图片)")
                for img in info['image_files']:
                    report_lines.append(f"    - {img.name}")
        
        # 生成修复建议
        if results['missing_images']:
            report_lines.append(f"\n🔧 修复建议:")
            report_lines.append(f"  需要为 {len(results['missing_images'])} 个CSV文件重新生成图片")
            missing_list = list(results['missing_images'].keys())
            report_lines.append(f"  缺失的CSV文件: {', '.join(missing_list[:10])}")
            if len(missing_list) > 10:
                report_lines.append(f"  ... 以及另外 {len(missing_list)-10} 个文件")
        
        report_lines.append("\n" + "=" * 60)
        return "\n".join(report_lines)
    
    def save_results_to_csv(self, results: Dict, output_file: str = "missing_files.csv"):
        """将结果保存到CSV文件"""
        data = []
        
        for csv_name, info in results['missing_images'].items():
            row = {
                'csv_filename': csv_name,
                'csv_path': str(info['csv_path']),
                'expected_images': info['expected_count'],
                'actual_images': info['actual_count'],
                'missing_count': info['expected_count'] - info['actual_count'],
                'status': info['status'],
                'existing_images': ', '.join([img.name for img in info['image_files']]),
                'missing_suffixes': ', '.join(info['missing_suffixes'])
            }
            data.append(row)
        
        if data:
            df = pd.DataFrame(data)
            df.to_csv(output_file, index=False, encoding='utf-8-sig')
            print(f"📄 结果已保存到: {output_file}")
            return output_file
        return None


def main():
    parser = argparse.ArgumentParser(description='检查CSV文件和图片文件的对应关系')
    parser.add_argument('csv_dir', help='CSV文件目录路径')
    parser.add_argument('img_dir', help='图片文件目录路径')
    parser.add_argument('--suffixes', nargs='+', default=['_chart1.png', '_chart2.png'],
                       help='图片文件后缀模式，例如: "_chart1.png _chart2.png"')
    parser.add_argument('--output', default='missing_files.csv',
                       help='输出CSV文件名')
    parser.add_argument('--verbose', '-v', action='store_true',
                       help='显示详细输出')
    
    args = parser.parse_args()
    
    try:
        # 创建检查器
        checker = FileChecker(args.csv_dir, args.img_dir, args.suffixes)
        checker.validate_directories()
        
        if args.verbose:
            print("🔍 正在扫描文件...")
        
        # 执行检查
        results = checker.check_missing_files()
        
        # 生成报告
        report = checker.generate_report(results)
        print(report)
        
        # 保存结果到CSV
        csv_file = checker.save_results_to_csv(results, args.output)
        
        if args.verbose and csv_file:
            print(f"\n📋 详细信息已保存到: {csv_file}")
        
        # 返回退出码（如果有缺失文件，返回1）
        if results['missing_images']:
            return 1
        else:
            return 0
            
    except FileNotFoundError as e:
        print(f"❌ 错误: {e}")
        return 1
    except Exception as e:
        print(f"❌ 发生错误: {str(e)}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    exit_code = main()
    exit(exit_code)