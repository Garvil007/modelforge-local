import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '../ui/Button/Button'
import { TechniqueTable } from '../features/catalog/TechniqueTable'
import { getTechniques } from '../features/catalog/types'
import styles from './LandingPage.module.css'

const FORMATS = [
  'ONNX',
  'TFLite',
  'TorchScript',
  'SavedModel',
  'safetensors',
  'GGUF',
  'OpenVINO',
  'TensorRT',
  'Core ML',
]

const STEPS = [
  { title: 'Upload', body: 'Drop a model file or point us at a Hugging Face repo.' },
  { title: 'Pick a method', body: 'Choose a compression technique or a target format.' },
  { title: 'Download', body: 'Watch progress live and download the result when it is ready.' },
]

export function LandingPage() {
  const navigate = useNavigate()
  const techniques = getTechniques()
  const [selectedTechnique, setSelectedTechnique] = useState(techniques[0]?.id ?? '')

  return (
    <>
      <section className={styles.hero}>
        <div className={styles.heroText}>
          <span className={styles.eyebrow}>Local-first model toolkit</span>
          <h1 className={styles.heroTitle}>
            Compress and convert <span className={styles.heroAccent}>any model.</span>
          </h1>
          <p className={styles.heroSubtitle}>
            Upload a model or import from Hugging Face. Quantize, prune, distill, or convert it to
            the format your runtime needs — see the accuracy trade-off before you commit.
          </p>
          <div className={styles.heroActions}>
            <Button onClick={() => navigate('/signup')}>Get started</Button>
            <Button variant="secondary" onClick={() => navigate('/app')}>
              Try it now
            </Button>
          </div>
          <dl className={styles.heroStats}>
            <div>
              <dt>Techniques</dt>
              <dd>{techniques.length}</dd>
            </div>
            <div>
              <dt>Formats</dt>
              <dd>{FORMATS.length}</dd>
            </div>
            <div>
              <dt>Runs</dt>
              <dd>on your machine</dd>
            </div>
          </dl>
        </div>
        <div className={styles.heroPanel} aria-hidden="true">
          <div className={styles.panelHead}>
            <span />
            <span />
            <span />
            <code>conversion</code>
          </div>
          <div className={styles.panelRow}>
            <code>model.onnx</code>
            <span className={styles.panelMuted}>48.2 MB</span>
          </div>
          <div className={styles.panelArrow}>
            <code>q_fp16</code>
            <span className={styles.panelMuted}>fp32 → fp16</span>
          </div>
          <div className={styles.panelRow}>
            <code>model.fp16.onnx</code>
            <span className={styles.panelOk}>24.1 MB</span>
          </div>
          <div className={styles.panelMetric}>
            <span>Output similarity</span>
            <strong>1.0000</strong>
          </div>
        </div>
      </section>

      <section className={styles.section}>
        <header className={styles.sectionHead}>
          <span className={styles.kicker}>01 · Techniques</span>
          <h2 className={styles.sectionTitle}>Compare techniques</h2>
          <p className={styles.sectionLede}>
            Four ways to shrink a model, each with its own cost/accuracy trade-off.
          </p>
        </header>
        <TechniqueTable
          techniques={techniques}
          value={selectedTechnique}
          onChange={setSelectedTechnique}
        />
      </section>

      <section className={styles.section}>
        <header className={styles.sectionHead}>
          <span className={styles.kicker}>02 · Formats</span>
          <h2 className={styles.sectionTitle}>Supported formats</h2>
        </header>
        <div className={styles.formats}>
          {FORMATS.map((format) => (
            <span key={format} className={styles.formatItem}>
              {format}
            </span>
          ))}
        </div>
      </section>

      <section className={styles.section}>
        <header className={styles.sectionHead}>
          <span className={styles.kicker}>03 · Workflow</span>
          <h2 className={styles.sectionTitle}>How it works</h2>
        </header>
        <div className={styles.steps}>
          {STEPS.map((step, index) => (
            <div key={step.title} className={styles.step}>
              <span className={styles.stepNumber}>{String(index + 1).padStart(2, '0')}</span>
              <h3>{step.title}</h3>
              <p>{step.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className={styles.cta}>
        <h2 className={styles.ctaTitle}>Start compressing for free</h2>
        <p className={styles.ctaSubtitle}>
          No credit card. No AWS account. Runs on your CPU or GPU.
        </p>
        <Button onClick={() => navigate('/signup')}>Start compressing for free</Button>
      </section>
    </>
  )
}
