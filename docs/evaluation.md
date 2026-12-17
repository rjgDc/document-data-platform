# Testing and Evaluation

## 1. Quality Assurance Strategy

The Document Data Platform uses automated software tests, database-backed integration tests, retrieval evaluation, and manual system verification.

The objectives are to verify:

- Functional correctness.
- Data quality and integrity.
- Incremental processing and idempotency.
- Transactional consistency.
- Failure handling and recovery.
- Retrieval behavior.
- Document visibility filtering.
- Source traceability.
- Evidence-based answering and abstention.
- Reproducible local deployment.

Software testing and retrieval evaluation are treated as separate quality assurance activities.

Passing software tests does not automatically imply high retrieval quality or correct business decisions.

## 2. Automated Test Suite

The verified test suite contains 101 automated tests implemented with pytest.

### Test Coverage

| Test Module | Tests | Responsibility |
|---|---:|---|
| test_database_connection.py | 1 | Database connectivity, schema availability, and vector support |
| test_bronze_repository.py | 1 | Raw document persistence and duplicate detection |
| test_document_processing.py | 7 | Document validation, transformation, and chunking |
| test_elt_pipeline.py | 6 | Incremental processing, versioning, transactions, and recovery |
| test_retrieval_repository.py | 26 | Database retrieval, filtering, scoring, and provenance |
| test_retrieval_service.py | 14 | Hybrid retrieval and rank fusion |
| test_answer_service.py | 10 | Answer orchestration, response modes, and abstention |
| test_answer_relevance.py | 17 | Lexical relevance and evidence selection |
| test_api.py | 19 | REST API behavior, validation, ingestion, and failure handling |
| **Total** | **101** | |

The number of passing tests is not a measurement of source code coverage. No statement or branch coverage percentage has been established.

### Running the Tests

With the Docker Compose services running:

```bash
docker compose exec -T app python -m pytest -q
```

For detailed output:

```bash
docker compose exec -T app python -m pytest -v
```

To execute an individual test module:

```bash
docker compose exec -T app python -m pytest tests/test_elt_pipeline.py -v
```

## 3. Testing Methodology

### 3.1 Unit Testing

Unit tests verify individual components independently of the complete application workflow.

Examples include:

- Document parsing and validation.
- Reciprocal Rank Fusion calculations.
- Ranking tie behavior.
- Candidate limit validation.
- Query token matching.
- Evidence selection.
- Answer response modes.
- Abstention behavior.

Service dependencies can be replaced with mocks through constructor-based dependency injection.

This allows ranking and answering behavior to be tested independently of PostgreSQL.

### 3.2 Integration Testing

Integration tests verify interactions between application components and the actual PostgreSQL database.

Examples include:

- Raw document persistence.
- Database uniqueness constraints.
- Foreign key constraints.
- Document version publication.
- Vector similarity calculations.
- Full-text search.
- Tenant and group filtering.
- Source provenance.

Database-backed tests are important because mocked repositories cannot verify actual SQL behavior, PostgreSQL constraints, or transaction semantics.

### 3.3 End-to-End Workflow Testing

Workflow tests verify the interaction between multiple processing stages.

The ELT tests cover the path from source document ingestion to persisted document versions and searchable chunks.

API tests verify the interaction between HTTP endpoints, application services, and persistence components.

The ingestion API idempotency test redirects ingestion to an isolated test dataset rather than modifying the bundled demonstration documents.

### 3.4 Test Data Isolation

Database-backed tests use dedicated test scopes.

These scopes use unique tenant identifiers and temporary source documents.

Test records are removed after execution.

Cleanup follows the dependency order of the relational model:

```text
Gold -> Silver -> Bronze
```

This prevents test data from interfering with the demonstration dataset.

The current test strategy is designed for sequential execution. Parallel database test execution has not been validated.

## 4. Data Quality and Integrity

### 4.1 Document Validation

The document processing tests verify that invalid source documents are rejected.

Covered scenarios include:

- Missing structured metadata.
- Missing required metadata values.
- Tenant inconsistencies.
- Empty document content.
- Invalid document encoding.
- Processing of documents outside the demonstration business domain.

Invalid documents remain available in the Bronze layer for inspection and potential recovery.

### 4.2 Idempotency

Repeated ingestion of unchanged documents must not create additional raw records, document versions, or chunks.

Verified clean database results:

| Metric | First Import | Repeated Import |
|---|---:|---:|
| Bronze inserted | 4 | 0 |
| Bronze existing | 0 | 4 |
| Documents completed | 4 | 0 |
| Documents failed | 0 | 0 |
| Gold chunks inserted | 5 | 0 |

The final database contains:

| Layer | Records |
|---|---:|
| Bronze | 4 |
| Silver | 4 |
| Gold | 5 |

Idempotency is supported by content hashing, application logic, and database uniqueness constraints.

### 4.3 Document Versioning

Versioning tests verify that:

- Changed document content can produce a new version.
- Historical document versions remain available.
- Current-version state is updated consistently.
- Previously ingested identical content follows the content-based deduplication policy.

The database enforces at most one current version per tenant and logical document.

### 4.4 Transactional Integrity

The publication workflow is tested using an intentionally induced database constraint violation during Gold publication.

The tests verify that:

- Partial Silver and Gold publication is rolled back.
- Previous current-version state remains consistent.
- Original Bronze content remains available.
- Processing failure is recorded.
- Failed processing can subsequently be retried.

This verifies transaction behavior using actual database operations rather than only simulated exceptions.

### 4.5 Concurrency and Recovery

Additional tests cover:

- PostgreSQL advisory locking.
- Prevention of conflicting publication processes.
- Recovery of interrupted processing states.
- Retry of failed document processing.

These tests do not constitute a production-scale concurrency or load benchmark.

## 5. Retrieval Evaluation

### 5.1 Evaluation Dataset

The evaluation dataset is stored in:

```text
eval/questions.jsonl
```

It contains six manually defined development cases based on synthetic insurance documents.

| Case | Topic | Expected Document | Expected Status |
|---|---|---|---|
| 1 | Glass damage and gross negligence | hausrat_2025 | answered |
| 2 | Bicycle theft and time restrictions | hausrat_2025 | answered |
| 3 | Consequential damage after animal bites | kfz_2025 | answered |
| 4 | Internal goodwill payment rules, permitted group | intern_kulanz_2025 | answered |
| 5 | Internal goodwill payment rules, non-permitted group | None | abstained |
| 6 | Unsupported drone damage question | None | abstained |

Four cases contain expected relevant documents.

Two cases test abstention.

The same dataset was used during development and final evaluation. It is not an independent test benchmark.

### 5.2 Evaluation Configuration

| Parameter | Value |
|---|---|
| Retrieval cutoff | Top 3 |
| Embedding model | hash:64 |
| Vector dimensions | 64 |
| Minimum vector similarity | 0.22 |
| RRF constant | 60 |
| Minimum query coverage | 0.5 |
| Minimum prefix length | 5 |

Three retrieval strategies are evaluated:

- PostgreSQL full-text search.
- pgvector cosine similarity search.
- Hybrid retrieval using Reciprocal Rank Fusion.

Retrieval metrics are calculated at document level, using the document identifiers associated with retrieved chunks.

Only the four answerable cases are included in retrieval metric calculations.

## 6. Evaluation Metrics

### 6.1 Recall@K

Recall measures the proportion of expected relevant documents retrieved within the first K results.

```text
Recall@K =
Number of relevant documents retrieved within top K
/
Total number of expected relevant documents
```

The implementation counts unique relevant document identifiers.

A higher recall indicates that more expected relevant documents were retrieved.

### 6.2 Hit Rate@K

Hit Rate measures whether at least one expected relevant document appears within the first K results.

```text
Hit Rate@K =
Number of cases with at least one relevant result
/
Number of evaluated cases
```

Unlike Recall, Hit Rate does not distinguish between retrieving one relevant document and retrieving several relevant documents for the same query.

### 6.3 Mean Reciprocal Rank (MRR@K)

Reciprocal Rank measures the position of the first relevant result.

```text
Reciprocal Rank = 1 / Rank of first relevant result
```

If no relevant result appears within the first K results, the reciprocal rank is zero.

Mean Reciprocal Rank is the average reciprocal rank across evaluated queries.

Examples:

| First Relevant Rank | Reciprocal Rank |
|---|---:|
| 1 | 1.0000 |
| 2 | 0.5000 |
| 3 | 0.3333 |
| Not retrieved within top 3 | 0.0000 |

MRR rewards retrieval systems that place relevant results near the beginning of the ranking.

### 6.4 Answerable Source Accuracy

Measures the proportion of answerable cases for which the application returns an answered status and selects an expected source.

This metric evaluates source selection, not complete factual or semantic answer correctness.

### 6.5 Abstention Accuracy

Measures the proportion of expected abstention cases for which the application abstains without returning source references or selected evidence.

### 6.6 End-to-End Source/Status Accuracy

Measures the proportion of all evaluation cases for which the expected response status and source selection criteria are satisfied.

This metric must not be interpreted as general answer accuracy.

## 7. Verified Evaluation Results

Run the evaluation with:

```bash
docker compose exec -T app python -m tests.eval_run
```

### 7.1 Retrieval Results

| Retrieval Mode | Cases | Recall@3 | Hit Rate@3 | MRR@3 |
|---|---:|---:|---:|---:|
| Full-Text Search | 4 | 1.0000 | 1.0000 | 1.0000 |
| Vector Search | 4 | 0.7500 | 0.7500 | 0.7500 |
| Hybrid Retrieval | 4 | 1.0000 | 1.0000 | 1.0000 |

Full-text and hybrid retrieval returned an expected relevant document at rank one for all four answerable cases.

Vector retrieval returned an expected relevant document at rank one for three of the four cases.

The metrics have identical values within each retrieval strategy because the current evaluation cases contain one expected relevant document each, and successful retrievals placed that document at rank one.

This does not mean that Recall, Hit Rate, and MRR are generally equivalent.

### 7.2 Answer Evaluation Results

| Metric | Result |
|---|---:|
| Answerable Source Accuracy | 4/4 |
| Abstention Accuracy | 2/2 |
| End-to-End Source/Status Accuracy | 6/6 |

All six cases satisfied the implemented source and status evaluation criteria.

These results do not establish complete answer correctness or production readiness.

### 7.3 Interpretation

Hybrid retrieval did not outperform full-text search on the current dataset.

The deterministic hash embedding provider represents lexical features rather than deep semantic meaning.

The small dataset and relatively direct terminology favor lexical retrieval.

A larger and more diverse evaluation dataset would be necessary to determine whether hybrid retrieval provides a measurable advantage.

## 8. Debugging and Answer Relevance Improvements

An earlier evaluation of the PostgreSQL implementation identified two important weaknesses.

### 8.1 Unsupported Question Returned Evidence

The unsupported drone damage question initially returned an unrelated insurance passage.

The passage shared a generic query term but did not address the actual topic.

The original evidence selection logic accepted insufficient lexical overlap.

### 8.2 Incomplete Evidence Selection

The question about consequential damage after animal bites initially returned a passage describing direct damage.

The correct source document had been retrieved, but the selected sentence did not answer the specific question.

The original evaluation still marked the case as successful because the expected document identifier was returned.

This demonstrated the difference between source accuracy and answer correctness.

### 8.3 Implemented Improvements

The AnswerService was extended with:

- Configurable minimum query coverage.
- Expanded stop-word filtering.
- Restricted prefix matching.
- Selection of multiple relevant sentences.
- Preservation of original sentence order.
- Abstention when relevance requirements are not satisfied.

The changes were verified through 17 dedicated answer relevance tests.

### 8.4 Before and After

| Metric | Initial Baseline | Improved Baseline |
|---|---:|---:|
| Answerable Source Accuracy | 4/4 | 4/4 |
| Abstention Accuracy | 1/2 | 2/2 |
| End-to-End Source/Status Accuracy | 5/6 | 6/6 |

Retrieval metrics remained unchanged.

The improvement occurred in evidence selection and abstention rather than in the underlying retrieval ranking.

The improved consequential damage response includes the relevant financial limit.

The unsupported drone damage question now produces an abstained response.

Because the same development cases were used to identify weaknesses and verify improvements, these results may reflect adaptation to the evaluation dataset.

## 9. Clean Installation Verification

An isolated Docker Compose project was created to verify initialization from an empty PostgreSQL database.

The test environment used:

| Component | Configuration |
|---|---|
| Compose project | ddp-clean-test |
| API host port | 8001 |
| PostgreSQL host port | 5434 |
| Database volume | Newly created and isolated |
| Application image | Built using existing Docker layer cache |

The verification sequence included:

1. Starting the database and application containers.
2. Waiting for successful health checks.
3. Verifying that all three data layers existed and contained zero records.
4. Running the initial ELT pipeline.
5. Repeating ingestion to verify idempotency.
6. Checking final database record counts.
7. Running all automated tests.
8. Running the complete development evaluation.
9. Removing the isolated test environment.
10. Verifying that the original development environment remained operational.

### Verified Results

| Verification | Result |
|---|---|
| Automatic database initialization | Passed |
| Database health check | Passed |
| Application health check | Passed |
| Initial ingestion | Passed |
| Repeated ingestion | Passed |
| Expected database counts | Passed |
| Automated tests | 101 passed |
| Test execution time | 10.21 seconds |
| Development evaluation | 6/6 source/status cases |
| Isolated environment cleanup | Passed |
| Original environment health | Passed |

The clean installation test verifies database initialization and application behavior with a new database volume.

It does not constitute a cache-free dependency installation or a fresh GitHub repository checkout.

## 10. Continuous Integration

The GitHub Actions workflow is defined in:

```text
.github/workflows/ci.yml
```

The workflow is configured to:

1. Check out the repository.
2. Prepare the development environment configuration.
3. Build and start Docker Compose services.
4. Wait for successful health checks.
5. Run the document ELT pipeline.
6. Execute automated tests.
7. Execute retrieval and answer evaluation.
8. Display service logs if a workflow step fails.
9. Remove the temporary CI infrastructure and database volume.

The automated tests act as a quality gate through their process exit status.

The evaluation script currently reports metrics and individual case results but does not enforce minimum metric thresholds through its exit status.

Therefore, successful evaluation execution alone does not guarantee that all evaluation cases passed.

Hosted GitHub Actions execution has not yet been verified.

## 11. Known Evaluation Limitations

The current quality assurance strategy has several limitations:

- Only six development evaluation cases.
- No independent holdout dataset.
- Synthetic demonstration documents.
- One expected relevant document per answerable query.
- Document-level rather than clause-level retrieval evaluation.
- No systematic semantic answer correctness evaluation.
- No automated verification that extracted passages contain all relevant conditions.
- No production-scale retrieval latency benchmark.
- No load or stress testing.
- No established source code coverage percentage.
- No automated evaluation metric regression thresholds.
- No production security testing.

For example, the bicycle theft response returns a relevant time restriction but does not necessarily include every applicable contractual condition.

A correct source reference does not guarantee a complete business answer.

## 12. Future Evaluation Improvements

Potential improvements include:

- Larger and more diverse document collections.
- Independent development and test datasets.
- Multiple relevant documents per query.
- Clause-level relevance annotations.
- Precision@K and normalized discounted cumulative gain (nDCG).
- Expected answer content annotations.
- Evidence completeness evaluation.
- Negation and temporal reasoning test cases.
- Retrieval latency measurements.
- Automated metric regression thresholds.
- Code coverage reporting.
- Load and concurrency testing.
- Authentication and authorization security tests.

These improvements are outside the current MVP scope.

## 13. Conclusion

The verified results demonstrate that the current application supports:

- Reproducible initialization of an empty database.
- Incremental and idempotent document processing.
- Transactional publication and failure recovery.
- Database-enforced data integrity.
- Filtered lexical and vector retrieval.
- Hybrid ranking.
- Traceable extractive answers.
- Controlled abstention.

All 101 automated tests passed in the verified local and Docker environments.

All six development evaluation cases satisfied the implemented source and response status criteria.

The results establish a functional and testable portfolio MVP, while the documented limitations define the boundaries of its current capabilities.
