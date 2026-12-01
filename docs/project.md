# Academic project notes

## Abstract and problem

Recall helps students practise from supplied material and identify where further study may be useful. Manually authored quizzes require drafting questions and reviewing answers. Recall uses NLP to select evidence, a pretrained Transformer to propose questions, and student response history to support difficulty selection. Its scope includes English source text and multiple-choice practice.

## Architecture and data flow

```mermaid
flowchart LR
    Student --> Browser
    Browser <--> Flask
    Flask <--> Services
    Services <--> SQLite
    Services --> NLP --> Transformer --> Validation --> Services
    SQLite --> Analytics --> Recommendation --> Services
    Analytics --> DifficultyModel --> Services
```

```mermaid
erDiagram
    STUDENT ||--o{ MATERIAL : uploads
    STUDENT ||--o{ QUIZ : owns
    MATERIAL ||--o{ QUIZ : supplies
    STUDENT ||--o{ ATTEMPT : submits
    QUIZ ||--o| ATTEMPT : produces
```

Primary keys identify rows. Foreign keys enforce ownership relationships at the data layer, while route checks enforce who can read each record. Questions and responses are stored as JSON snapshots under quizzes and attempts. This preserves the option order and evidence seen by the learner. Topic aggregates are calculated from graded data.

## Algorithms and mathematics

- **Passage ranking.** TF-IDF combines the frequency of a term in a passage with an inverse frequency across passages. A matrix product between normalized vectors gives cosine similarity with the requested topic. High scores identify passages with relevant terms.
- **Generation.** FLAN-T5 encodes a prompt and source evidence into contextual representations, then decodes a question as tokens. Anchored terms give the model a target, and evidence and question-answer checks reject inconsistent drafts. These checks cannot prove that distractors are equally plausible or that every question is unambiguous.
- **Difficulty model.** The training target is a binary correct response. Prior overall and topic accuracy are fractions of earlier correct responses. The candidate difficulty is a categorical input. Logistic regression maps a weighted feature sum through the sigmoid function, which produces a probability between zero and one. Decision trees split records by feature values and Random Forest combines multiple trees. Validation log loss selects a model that assigns useful probabilities. At inference the app chooses the candidate closest to a configurable design target of 70% predicted correctness, currently defined in code.
- **Recommendations.** Topic accuracy and sample counts support transparent rules for revision, practice, and progression. Thresholds are product defaults.

## Experiment and limitations

The training command generates simulated responses unless given a CSV. The simulator models ability, difficulty, topic affinity, and gradual improvement. Students are split across train, validation, and test. Features use only responses from strictly earlier completion times, preprocessing is fitted within the training pipeline, and the final test is applied after model selection. The [experiment JSON](../artifacts/difficulty-v1.json) records the observed accuracy, precision, recall, F1, log loss, and confusion matrices. Scores measure performance on the simulator. They cannot establish effectiveness on actual students.

For educational validation, have reviewers independently score question relevance, clarity, answer correctness, ambiguity, and source support. Record rejected candidates and duplicate rates across diverse subjects. BLEU and ROUGE measure wording overlap, which cannot establish correctness. Measure recommendation coverage, uptake, and later performance with consenting learners. A comparison group would help distinguish the effect of recommendations from normal improvement. Human review and learner outcome evaluation remain open.

Scanned PDFs need OCR. Tables, images, and equations may extract poorly. The configured difficulty guides question prompts and is an uncalibrated label. The model may return fewer questions than requested. Short passages and specialised vocabulary can produce too few distractors. Future work includes OCR, expert difficulty labels, held-out learner validation, and a broader question quality benchmark.

## References

- Raffel et al., *Exploring the Limits of Transfer Learning with a Unified Text-to-Text Transformer*.
- Chung et al., *Scaling Instruction-Finetuned Language Models*.
- Breiman, *Random Forests*.
- Pedregosa et al., *Scikit-learn: Machine Learning in Python*.
