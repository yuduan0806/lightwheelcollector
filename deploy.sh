#!/bin/bash
# deploy.sh — 一键部署到云主机（在云主机上运行）
# 用法：bash deploy.sh
set -e

APP_DIR="/opt/wechat-mp-agent"
REPO_URL="你的代码仓库地址"  # 如果用 git 推送：填 GitHub/Gitee repo URL
                               # 如果直接 scp 上传代码：注释掉 git 相关行

echo "===> 安装系统依赖"
sudo apt-get update -qq
sudo apt-get install -y python3.11 python3.11-venv python3-pip nginx certbot python3-certbot-nginx git curl

echo "===> 拉取代码（已有代码则更新）"
if [ -d "$APP_DIR" ]; then
    cd "$APP_DIR"
    git pull
else
    sudo git clone "$REPO_URL" "$APP_DIR"
    sudo chown -R ubuntu:ubuntu "$APP_DIR"
    cd "$APP_DIR"
fi

echo "===> 创建目录"
mkdir -p data uploads

echo "===> 配置环境变量（首次部署需要手动编辑 .env）"
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo ""
    echo "⚠️  请先编辑 .env 文件填入真实配置："
    echo "   nano $APP_DIR/.env"
    echo ""
    echo "填好后重新运行：bash $APP_DIR/deploy.sh"
    exit 1
fi

echo "===> 安装 Python 依赖"
python3.11 -m venv venv
source venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q

echo "===> 配置 systemd 服务"
sudo sed "s|/opt/wechat-mp-agent|$APP_DIR|g" deploy/wechat-mp.service \
    | sudo tee /etc/systemd/system/wechat-mp.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable wechat-mp
sudo systemctl restart wechat-mp

echo "===> 配置 Nginx"
DOMAIN=$(grep SERVER_HOST .env | cut -d= -f2 | tr -d ' ')
echo ""
echo "请输入你的域名（或直接回车跳过，用 IP 访问）："
read -r DOMAIN_INPUT
if [ -n "$DOMAIN_INPUT" ]; then
    sudo sed "s/你的域名.com/$DOMAIN_INPUT/g" deploy/nginx.conf \
        | sudo tee /etc/nginx/sites-available/wechat-mp > /dev/null
    sudo ln -sf /etc/nginx/sites-available/wechat-mp /etc/nginx/sites-enabled/wechat-mp
    sudo rm -f /etc/nginx/sites-enabled/default
    sudo nginx -t && sudo systemctl reload nginx
    echo ""
    echo "申请 HTTPS 证书（需要域名已解析到本机 IP）："
    echo "  sudo certbot --nginx -d $DOMAIN_INPUT"
fi

echo ""
echo "=============================="
echo "✅ 部署完成！"
echo ""
echo "服务状态：sudo systemctl status wechat-mp"
echo "查看日志：sudo journalctl -u wechat-mp -f"
echo "健康检查：curl http://localhost:8080/health"
echo ""
echo "微信公众号后台填写："
echo "  服务器地址（URL）：http://你的域名/wechat"
echo "  Token：.env 里的 WECHAT_TOKEN"
echo "=============================="
