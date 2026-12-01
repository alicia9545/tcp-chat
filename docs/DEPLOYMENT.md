# Cloud Deployment (AWS EC2 example; Azure/GCP are equivalent)

The chat service speaks raw TCP, so it is **not** reachable through an HTTP URL. Submit the **public IP/hostname and port 5555**
plus the client command. Replace `<...>` placeholders; commands assume the AWS CLI is configured.

## 0. Before you create anything: cost and free-tier check
* Open the AWS Billing console → *Free Tier* and confirm what your account actually includes (the rules differ by account age/plan; do not assume).
* Create a **budget with email alerts** (Billing → Budgets) before launching anything, e.g. a low monthly amount.
* Estimated-cost statement for the report: `hourly price of the instance type × hours running + EBS volume (GB-month) + public IPv4 address (per hour) + data out`.
  Look up each unit price in the AWS Pricing Calculator on the day you deploy and write the total for your planned hours (a few hours of demo).

## 1. Network and firewall (security group)
```bash
aws ec2 create-security-group --group-name tcp-chat-sg --description "tcp chat" --vpc-id <vpc-id>
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 5555 --cidr 0.0.0.0/0     # chat
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 22   --cidr <YOUR_IP>/32   # admin only
```
Only those two inbound rules; no other ports. 5555 is open to the world because the demo clients can be anywhere;
you may restrict it to your classmates' IPs for the demonstration.

## 2. Launch the instance
```bash
aws ec2 create-key-pair --key-name tcp-chat-key --query KeyMaterial --output text > tcp-chat-key.pem && chmod 400 tcp-chat-key.pem
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text)
aws ec2 run-instances --image-id "$AMI" --instance-type <smallest type covered by your free tier/credits> \
  --key-name tcp-chat-key --security-group-ids <sg-id> --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=tcp-chat}]'
```
Never commit `tcp-chat-key.pem` (it is in `.gitignore`).

## 3. Install and run (Option A: systemd, no Docker)
```bash
ssh -i tcp-chat-key.pem ubuntu@<public-ip>
sudo useradd --system --no-create-home chat
sudo git clone <your-repo-url> /opt/tcp-chat        # or scp the folder
sudo cp /opt/tcp-chat/deploy/tcp-chat.service /etc/systemd/system/
printf 'CHAT_PORT=5555\nCHAT_LOG_LEVEL=INFO\nCHAT_LOG_FILE=/var/log/tcp-chat/server.log\n' | sudo tee /etc/tcp-chat.env
sudo systemctl daemon-reload && sudo systemctl enable --now tcp-chat
sudo systemctl status tcp-chat          # running?
sudo ss -ltnp | grep 5555               # listening on 0.0.0.0:5555?
```
Option B (Docker): `sudo apt install -y docker.io docker-compose-v2 && cd /opt/tcp-chat && sudo docker compose -f deploy/docker-compose.yml up -d --build`.

## 4. TLS decision
The server supports TLS (`CHAT_TLS_CERT`, `CHAT_TLS_KEY`). Without a domain name you cannot get a publicly trusted certificate, so use a
**self-signed certificate** whose SAN is the instance's public IP and give the client the certificate file as the trust anchor:
```bash
sudo mkdir -p /opt/tcp-chat/certs && cd /opt/tcp-chat/certs
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 14 -keyout server.key -out server.pem -subj "/CN=tcp-chat" -addext "subjectAltName=IP:<public-ip>"
sudo chown chat server.key && sudo chmod 600 server.key
echo 'CHAT_TLS_CERT=/opt/tcp-chat/certs/server.pem
CHAT_TLS_KEY=/opt/tcp-chat/certs/server.key' | sudo tee -a /etc/tcp-chat.env && sudo systemctl restart tcp-chat
# client (copy server.pem to the client machine first - it is public, the .key is not):
python3 -m chat.client <public-ip> 5555 alice --tls --cafile server.pem
```
State in the report whether the final deployment used TLS. Limitations to justify if you run without it: no domain → no public CA;
self-signed means each client must be given the certificate out of band; plain TCP is used only for the packet-capture demonstrations
because TLS encrypts the payload Wireshark would otherwise show. A new public IP (stop/start without an Elastic IP) invalidates the certificate SAN.

## 5. Verify and collect evidence
1. From two different machines: `python3 -m chat.client <public-ip> 5555 alice` and `... bob`; exchange messages both ways, then disconnect and reconnect one.
2. Screenshot both terminals side by side (or record a short video). On the server: `sudo journalctl -u tcp-chat -n 50` or the log file.
3. Failure drill for the demo: stop the service, show the client error; change `CHAT_PORT`, update the security group, reconnect.

## 6. Operations: start / restart / stop / cleanup
```bash
sudo systemctl start|restart|stop tcp-chat      # service lifecycle
aws ec2 stop-instances      --instance-ids <i-id>   # pauses compute billing (EBS + IPs may still bill)
aws ec2 terminate-instances --instance-ids <i-id>   # safe cleanup when finished
aws ec2 delete-security-group --group-id <sg-id>    # after the instance is gone
aws ec2 delete-key-pair --key-name tcp-chat-key; rm tcp-chat-key.pem
```
Also release any Elastic IP, delete leftover EBS volumes/snapshots, and check Billing the next day to confirm charges stopped.
Secrets: none are required by the app; the only sensitive files are the SSH key and the TLS private key, both outside Git.
