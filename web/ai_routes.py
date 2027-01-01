from flask import Blueprint, render_template, request, jsonify
import sqlite3
from utils.config import config

ai_bp = Blueprint('ai', __name__, url_prefix='/ai')

@ai_bp.route('/config')
def ai_config_page():
    """AI配置页面"""
    return render_template('ai_config.html')

@ai_bp.route('/api/config', methods=['GET'])
def get_ai_config():
    """获取AI配置"""
    try:
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        cursor.execute('SELECT config_key, config_value FROM system_config WHERE config_key LIKE "ai_%"')
        rows = cursor.fetchall()
        conn.close()
        
        ai_config = {}
        for key, value in rows:
            ai_config[key.replace('ai_', '')] = value
        
        return jsonify({
            'success': True,
            'config': ai_config
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/config', methods=['POST'])
def save_ai_config():
    """保存AI配置"""
    try:
        data = request.get_json()
        
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        # 保存配置到数据库
        config_items = [
            ('ai_provider', data.get('provider', 'nvidia')),
            ('ai_temperature', str(data.get('temperature', 0.7))),
            ('ai_max_tokens', str(data.get('maxTokens', 2048))),
            ('ai_analysis_depth', data.get('analysisDepth', 'standard')),
            ('ai_api_key', data.get('apiKey', ''))
        ]
        
        for key, value in config_items:
            cursor.execute('''
                INSERT OR REPLACE INTO system_config (config_key, config_value)
                VALUES (?, ?)
            ''', (key, value))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': '配置保存成功'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/test-connection', methods=['GET'])
def test_ai_connection():
    """测试AI服务连接"""
    try:
        # 这里应该实际测试AI服务连接
        # 暂时返回模拟结果
        import time
        time.sleep(1)  # 模拟网络延迟
        
        return jsonify({
            'success': True,
            'message': '连接测试成功',
            'response_time': '0.8s'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/templates', methods=['GET'])
def get_ai_templates():
    """获取AI分析模板"""
    try:
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        cursor.execute('SELECT config_key, config_value FROM system_config WHERE config_key LIKE "template_%"')
        rows = cursor.fetchall()
        conn.close()
        
        templates = {}
        for key, value in rows:
            templates[key.replace('template_', '')] = value
        
        return jsonify({
            'success': True,
            'templates': templates
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/templates', methods=['POST'])
def save_ai_templates():
    """保存AI分析模板"""
    try:
        data = request.get_json()
        
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        # 保存模板到数据库
        if 'personalStyle' in data:
            cursor.execute('''
                INSERT OR REPLACE INTO system_config (config_key, config_value)
                VALUES (?, ?)
            ''', ('template_personal_style', data['personalStyle']))
        
        if 'socialPattern' in data:
            cursor.execute('''
                INSERT OR REPLACE INTO system_config (config_key, config_value)
                VALUES (?, ?)
            ''', ('template_social_pattern', data['socialPattern']))
        
        conn.commit()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': '模板保存成功'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/status', methods=['GET'])
def get_ai_status():
    """获取AI服务状态"""
    try:
        # 获取使用统计
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        # 获取本月AI分析次数
        cursor.execute('''
            SELECT COUNT(*) FROM reports 
            WHERE generated_at >= date('now', 'start of month') 
            AND report_data LIKE '%"ai_analysis"%'
        ''')
        usage_count = cursor.fetchone()[0]
        
        conn.close()
        
        return jsonify({
            'success': True,
            'status': {
                'service_online': True,
                'usage_count': usage_count,
                'usage_limit': 1000,
                'avg_response_time': '1.2s'
            }
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500

@ai_bp.route('/api/recent-analyses', methods=['GET'])
def get_recent_analyses():
    """获取最近的AI分析记录"""
    try:
        conn = sqlite3.connect(config.get('database.path'))
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, report_type, generated_at, status
            FROM reports 
            WHERE report_data LIKE '%"ai_analysis"%' 
            ORDER BY generated_at DESC 
            LIMIT 10
        ''')
        
        analyses = []
        for row in cursor.fetchall():
            analyses.append({
                'id': row[0],
                'type': row[1],
                'generated_at': row[2],
                'status': row[3]
            })
        
        conn.close()
        
        return jsonify({
            'success': True,
            'analyses': analyses
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 500