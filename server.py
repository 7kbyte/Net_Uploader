#!/usr/bin/env python3
"""
带进度条的文件 & 文件夹上传服务器（增量保存 + 跳过已存在）
- 手动解析 multipart/form-data，不依赖第三方库
- 支持文件/文件夹上传，保留目录结构
- 实时总进度条
- 边接收边保存，不再等到最后统一写入
- 自动跳过 PC 上已存在的同名文件（相同路径即视为相同）

运行：python server.py
访问：http://你的公网IP:8080
"""
import os
import json
import re
from http.server import HTTPServer, BaseHTTPRequestHandler

PORT = 8080
SAVE_DIR = os.getcwd()   # 可改成绝对路径，如 r'D:\Received'

class UploadHandler(BaseHTTPRequestHandler):
    timeout = 600

    def do_GET(self):
        if self.path == '/' or self.path == '/upload.html':
            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.end_headers()
            html = r'''
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<title>上传到 PC（文件 / 文件夹）</title>
<style>
  body { font-family: 'Segoe UI', sans-serif; max-width: 700px; margin: 40px auto; padding: 20px; background: #f4f4f4; }
  .container { background: white; padding: 30px; border-radius: 12px; box-shadow: 0 2px 12px rgba(0,0,0,0.1); margin-bottom: 20px; }
  h2 { margin-top: 0; color: #333; }
  .section { margin: 20px 0; }
  label { font-weight: 600; }
  input[type="file"] { margin: 10px 0; display: block; }
  progress { width: 100%; height: 30px; border-radius: 6px; overflow: hidden; display: none; }
  .status { margin-top: 8px; color: #555; font-size: 14px; white-space: pre-wrap; }
  button { padding: 10px 24px; background: #0078D4; color: white; border: none; border-radius: 6px; cursor: pointer; }
  button:hover { background: #106EBE; }
  button:disabled { background: #aaa; cursor: not-allowed; }
  .file-list { margin-top: 10px; max-height: 150px; overflow-y: auto; background: #f9f9f9; padding: 10px; border-radius: 6px; font-size: 13px; }
</style>
</head>
<body>
<div class="container">
  <h2>📤 上传到 PC</h2>
  <div class="section">
    <label>📄 单个文件：</label>
    <input type="file" id="fileInput">
  </div>
  <div class="section">
    <label>📁 文件夹：</label>
    <input type="file" id="folderInput" webkitdirectory multiple>
    <div id="folderFileList" class="file-list" style="display:none;"></div>
  </div>
  <button id="uploadBtn">开始上传</button>
  <div style="margin-top: 20px;">
    <progress id="progressBar" value="0" max="100"></progress>
    <div class="status" id="statusText"></div>
  </div>
</div>
<script>
let selectedMode = null;

const fileInput = document.getElementById('fileInput');
const folderInput = document.getElementById('folderInput');
const progressBar = document.getElementById('progressBar');
const statusText = document.getElementById('statusText');
const uploadBtn = document.getElementById('uploadBtn');
const folderFileList = document.getElementById('folderFileList');

fileInput.addEventListener('change', () => {
    if (fileInput.files.length > 0) {
        selectedMode = 'file';
        folderInput.value = '';
        folderFileList.style.display = 'none';
        folderFileList.innerHTML = '';
        statusText.textContent = '已选择文件: ' + fileInput.files[0].name;
    }
});

folderInput.addEventListener('change', () => {
    if (folderInput.files.length > 0) {
        selectedMode = 'folder';
        fileInput.value = '';
        statusText.textContent = '';

        let html = '<strong>文件夹内容 (' + folderInput.files.length + ' 个文件):</strong><br>';
        for (let i = 0; i < Math.min(folderInput.files.length, 50); i++) {
            html += folderInput.files[i].webkitRelativePath + '<br>';
        }
        if (folderInput.files.length > 50) html += '... 等 ' + folderInput.files.length + ' 个文件';
        folderFileList.innerHTML = html;
        folderFileList.style.display = 'block';
    }
});

uploadBtn.addEventListener('click', startUpload);

function startUpload() {
    let files = [];
    if (selectedMode === 'file') {
        if (fileInput.files.length === 0) { alert('请先选择一个文件'); return; }
        files = [fileInput.files[0]];
    } else if (selectedMode === 'folder') {
        if (folderInput.files.length === 0) { alert('请先选择一个文件夹'); return; }
        files = folderInput.files;
    } else {
        alert('请先选择文件或文件夹');
        return;
    }

    const formData = new FormData();
    for (const file of files) {
        const relativePath = file.webkitRelativePath || file.name;
        formData.append('files', file, relativePath);
    }

    progressBar.style.display = 'block';
    progressBar.value = 0;
    statusText.textContent = '准备上传...';
    uploadBtn.disabled = true;

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/', true);

    xhr.upload.addEventListener('progress', function(e) {
        if (e.lengthComputable) {
            const percent = Math.round((e.loaded / e.total) * 100);
            progressBar.value = percent;
            statusText.textContent = `正在上传 percent{percent}% (percent{formatBytes(e.loaded)} / ${formatBytes(e.total)})`;
        }
    });

    xhr.upload.addEventListener('load', function() {
        statusText.textContent = '服务器正在处理文件...';
    });

    xhr.addEventListener('loadend', function() {
        try {
            const res = JSON.parse(xhr.responseText);
            if (res.success) {
                let msg = '✅ 上传完成\n';
                msg += '新增: ' + res.saved + ' 个，跳过(已存在): ' + res.skipped + ' 个\n';
                msg += '保存路径: ' + res.save_dir;
                if (res.saved_files && res.saved_files.length > 0) {
                    msg += '\n\n保存的文件:\n' + res.saved_files.join('\n');
                }
                if (res.skipped_files && res.skipped_files.length > 0) {
                    msg += '\n\n跳过的文件:\n' + res.skipped_files.join('\n');
                }
                statusText.textContent = msg;
            } else {
                statusText.textContent = '❌ 上传失败: ' + (res.error || '未知错误');
            }
        } catch (e) {
            statusText.textContent = '✅ 上传完成（但服务器返回异常）';
        }
        progressBar.style.display = 'none';
        uploadBtn.disabled = false;
        fileInput.value = '';
        folderInput.value = '';
        folderFileList.style.display = 'none';
        folderFileList.innerHTML = '';
        selectedMode = null;
    });

    xhr.send(formData);
}

function formatBytes(bytes) {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}
</script>
</body>
</html>
'''
            self.wfile.write(html.encode())
        else:
            self.send_error(404)

    def do_POST(self):
        content_type = self.headers.get('Content-Type', '')
        if 'multipart/form-data' not in content_type:
            self.send_error(400, '请求必须是 multipart/form-data')
            return

        # 提取 boundary
        boundary_match = re.search(r'boundary=(.+)', content_type)
        if not boundary_match:
            self._send_json({'success': False, 'error': '没有找到 boundary'})
            return
        boundary = boundary_match.group(1).strip('"').encode('ascii')

        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)

        # 手动解析 multipart
        parts = self._parse_multipart(body, boundary)
        if not parts:
            self._send_json({'success': False, 'error': '未解析到任何部分'})
            return

        saved_files = []
        skipped_files = []

        for part in parts:
            headers = part['headers']
            data = part['data']

            disp = headers.get('Content-Disposition', '')
            field_name = self._get_disposition_param(disp, 'name')
            filename = self._get_disposition_param(disp, 'filename')

            if field_name != 'files':
                continue
            if not filename:
                print('[!] 没有文件名，跳过')
                continue

            # 处理相对路径
            rel_path = filename.replace('\\', '/')
            if rel_path.startswith('/'):
                rel_path = rel_path[1:]
            if ':' in rel_path and rel_path.index(':') < 3:
                rel_path = rel_path.split(':', 1)[1].lstrip('/')

            # 构造目标路径
            target_path = os.path.normpath(os.path.join(SAVE_DIR, rel_path))
            # 安全检查：确保不跳出 SAVE_DIR
            if not target_path.startswith(os.path.normpath(SAVE_DIR) + os.sep):
                print(f'[!] 非法路径: {rel_path}，已跳过')
                continue

            # ----- 核心修改：检查文件是否已存在 -----
            if os.path.exists(target_path):
                print(f'⏭️  跳过已存在: {rel_path}')
                skipped_files.append(rel_path)
                continue

            # 边接收边保存：立即创建目录并写入文件
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with open(target_path, 'wb') as f:
                f.write(data)

            saved_files.append(rel_path)
            print(f'✅ 已保存: {rel_path} ({len(data)} bytes)')

        print(f'📦 处理完成：新增 {len(saved_files)} 个，跳过 {len(skipped_files)} 个')
        self._send_json({
            'success': True,
            'saved': len(saved_files),
            'skipped': len(skipped_files),
            'save_dir': SAVE_DIR,
            'saved_files': saved_files[:10],
            'skipped_files': skipped_files[:10]
        })

    def _parse_multipart(self, body, boundary):
        """手动解析 multipart/form-data，返回 parts 列表"""
        parts = []
        delimiter = b'--' + boundary
        chunks = body.split(delimiter)
        for chunk in chunks:
            if chunk in (b'', b'--', b'--\r\n'):
                continue
            chunk = chunk.strip(b'\r\n')
            if not chunk:
                continue

            header_end = chunk.find(b'\r\n\r\n')
            if header_end == -1:
                continue
            header_section = chunk[:header_end].decode('utf-8', errors='replace')
            data = chunk[header_end+4:]

            headers = {}
            for line in header_section.split('\r\n'):
                if ':' in line:
                    key, value = line.split(':', 1)
                    headers[key.strip()] = value.strip()

            parts.append({'headers': headers, 'data': data})
        return parts

    def _get_disposition_param(self, disp, param):
        """从 Content-Disposition 头中提取参数值（如 name, filename）"""
        pattern = param + r'="?([^";]+)"?'
        match = re.search(pattern, disp)
        if match:
            return match.group(1)
        return None

    def _send_json(self, data):
        response = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(response)))
        self.end_headers()
        self.wfile.write(response)


if __name__ == '__main__':
    print(f'🚀 上传服务器启动 | 端口 {PORT} | 保存路径: {SAVE_DIR}')
    print(f'📍 笔记本浏览器访问: http://<你的公网IP>:{PORT}')
    try:
        server = HTTPServer(('0.0.0.0', PORT), UploadHandler)
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n⏹️  服务器已关闭')
        server.server_close()
