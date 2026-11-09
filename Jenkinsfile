// Agent requirements and future live-test credentials: ci/README.md
pipeline {
    agent { label 'ai-grid-e2e' }
    options {
        timestamps()
        timeout(time: 20, unit: 'MINUTES')
    }
    parameters {
        booleanParam(name: 'RUN_TENANT_SMOKE', defaultValue: false,
            description: 'Run real tenant API smoke, then UI smoke; creates and revokes test-owned keys')
        string(name: 'GRID_ENVIRONMENT_CREDENTIAL', defaultValue: '',
            description: 'Secret-file credential containing the common ai-grid.yaml')
        string(name: 'SMOKE_INPUTS_CREDENTIAL', defaultValue: '',
            description: 'Secret-file credential containing tenant-smoke.yaml (environment: ai-grid.yaml)')
        string(name: 'SMOKE_PASSWORD_CREDENTIAL', defaultValue: '',
            description: 'Secret-text credential for U-T-A1; bind as QE_SMOKE_PASSWORD')
    }
    environment {
        UV_CACHE_DIR = "${WORKSPACE}/.cache/uv"
    }
    stages {
        stage('Install') {
            steps {
                dir('reports') { deleteDir() }
                sh 'uv sync --frozen --extra dev --extra ui'
            }
        }
        stage('Static checks') {
            steps {
                sh 'uv run --frozen --extra dev --extra ui ruff check .'
                sh 'uv run --frozen --extra dev --extra ui ruff format --check .'
                sh 'uv run --frozen --extra dev --extra ui mypy'
                sh 'uv run --frozen --extra dev --extra ui python -m ai_grid_e2e.cli_reference --check'
            }
        }
        stage('Utility tests') {
            steps {
                sh 'uv run --frozen --extra dev --extra ui pytest tests/unit --cov=ai_grid_e2e --cov-report=term-missing --cov-report=xml:reports/coverage/coverage.xml --junitxml=reports/unit.xml'
            }
        }
        stage('Tenant smoke configuration') {
            when { expression { params.RUN_TENANT_SMOKE } }
            steps {
                script {
                    if (!params.GRID_ENVIRONMENT_CREDENTIAL?.trim() ||
                        !params.SMOKE_INPUTS_CREDENTIAL?.trim() ||
                        !params.SMOKE_PASSWORD_CREDENTIAL?.trim()) {
                        error('Live smoke requires all three configuration/password credential IDs')
                    }
                }
                withCredentials([
                    file(credentialsId: params.GRID_ENVIRONMENT_CREDENTIAL, variable: 'GRID_ENV_FILE'),
                    file(credentialsId: params.SMOKE_INPUTS_CREDENTIAL, variable: 'SMOKE_INPUTS_FILE')
                ]) {
                    sh '''
                        umask 077
                        mkdir -p .config
                        chmod 700 .config
                        cp "$GRID_ENV_FILE" .config/ai-grid.yaml
                        cp "$SMOKE_INPUTS_FILE" .config/tenant-smoke.yaml
                        chmod 600 .config/ai-grid.yaml .config/tenant-smoke.yaml
                    '''
                }
            }
        }
        stage('Tenant API smoke') {
            when { expression { params.RUN_TENANT_SMOKE } }
            steps {
                withCredentials([
                    string(credentialsId: params.SMOKE_PASSWORD_CREDENTIAL,
                        variable: 'QE_SMOKE_PASSWORD')
                ]) {
                    sh 'uv run --frozen --extra dev --extra ui pytest tests/functional/tenant/test_smoke.py --run-live --tb=short --junitxml=reports/tenant-api-smoke.xml'
                }
            }
        }
        stage('Tenant UI smoke') {
            when { expression { params.RUN_TENANT_SMOKE } }
            steps {
                withCredentials([
                    string(credentialsId: params.SMOKE_PASSWORD_CREDENTIAL,
                        variable: 'QE_SMOKE_PASSWORD')
                ]) {
                    sh 'uv run --frozen --extra dev --extra ui pytest tests/scenarios/tenant/test_smoke.py --run-live --tb=short --junitxml=reports/tenant-ui-smoke.xml'
                }
            }
        }
    }
    post {
        always {
            junit testResults: 'reports/*.xml', allowEmptyResults: true
            archiveArtifacts artifacts: 'reports/coverage/coverage.xml', allowEmptyArchive: true
        }
    }
}

