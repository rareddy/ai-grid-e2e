// Agent requirements and future live-test credentials: ci/README.md
pipeline {
    agent { label 'ai-grid-e2e' }
    options {
        timestamps()
        timeout(time: 20, unit: 'MINUTES')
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
    }
    post {
        always {
            junit testResults: 'reports/*.xml', allowEmptyResults: true
            archiveArtifacts artifacts: 'reports/coverage/coverage.xml', allowEmptyArchive: true
        }
    }
}

