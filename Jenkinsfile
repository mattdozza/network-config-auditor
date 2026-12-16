// CI/CD pipeline for the Automated Network Configuration Auditor.
// Triggered by a GitHub webhook on every push (pollSCM is the fallback when the
// Jenkins server cannot be reached from GitHub, e.g. inside the DEVASC VM).
//
// Jenkins credentials to create (Manage Jenkins > Credentials):
//   iosxe-sandbox    Username with password  (NETCONF login for the switch)
//   webex-bot-token  Secret text             (Webex bot access token)
//   webex-room-id    Secret text             (Level 1 Support space id)

pipeline {
    agent any

    parameters {
        booleanParam(name: 'LIVE_AUDIT', defaultValue: true,
                     description: 'Audit the real device over NETCONF after tests pass')
    }

    triggers {
        githubPush()
        pollSCM('H/5 * * * *')
    }

    options {
        timestamps()
        timeout(time: 15, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    environment {
        DEVICE_HOST = '10.10.20.181'   // DevNet Catalyst 9300 sandbox, reached over the sandbox VPN
        DEVICE_PORT = '830'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
            }
        }

        stage('Install dependencies') {
            steps {
                sh '''
                    python3 -m venv .venv
                    . .venv/bin/activate
                    pip install --quiet --upgrade pip
                    pip install --quiet -r requirements-dev.txt
                '''
            }
        }

        stage('Lint') {
            steps {
                sh '. .venv/bin/activate && flake8 auditor tests'
            }
        }

        stage('Unit tests') {
            steps {
                sh '. .venv/bin/activate && python -m pytest --junitxml=reports/junit.xml'
            }
            post {
                always {
                    junit 'reports/junit.xml'
                }
            }
        }

        stage('Audit sample config (smoke test)') {
            steps {
                // Exit code 1 = drift found, which is the expected result for this sample.
                sh '''
                    . .venv/bin/activate
                    set +e
                    python -m auditor --mock samples/running_config_drifted.xml --no-alert --quiet
                    rc=$?
                    set -e
                    [ "$rc" -eq 1 ] || { echo "Expected drift (exit 1), got $rc"; exit 1; }
                '''
            }
        }

        stage('L1 change workflow (mock device)') {
            steps {
                // Apply the sample change request to an in-memory copy of the sample config.
                sh '''
                    . .venv/bin/activate
                    python -m auditor.change --request changes/l1_request.yaml \
                        --mock samples/running_config_compliant.xml --no-alert
                '''
            }
        }

        stage('Live NETCONF audit') {
            when {
                allOf {
                    branch 'main'
                    expression { params.LIVE_AUDIT }
                }
            }
            steps {
                withCredentials([
                    usernamePassword(credentialsId: 'iosxe-sandbox',
                                     usernameVariable: 'DEVICE_USERNAME',
                                     passwordVariable: 'DEVICE_PASSWORD'),
                    string(credentialsId: 'webex-bot-token', variable: 'WEBEX_BOT_TOKEN'),
                    string(credentialsId: 'webex-room-id', variable: 'WEBEX_ROOM_ID'),
                ]) {
                    script {
                        def rc = sh(script: '. .venv/bin/activate && python -m auditor',
                                    returnStatus: true)
                        if (rc == 1) {
                            unstable('Configuration drift found; Webex alert sent to Level 1 Support.')
                        } else if (rc != 0) {
                            error("Audit could not run (exit code ${rc}).")
                        }
                    }
                }
            }
        }
    }

    post {
        always {
            archiveArtifacts artifacts: 'output/**', allowEmptyArchive: true
        }
    }
}
