import {
  AttributionControl,
  Map as MapLibre,
  Marker,
  NavigationControl,
  setWorkerUrl,
} from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useRef, useState } from 'react'

// MapLibre devine l'adresse de son worker, et se trompe une fois compilé par Vite.
setWorkerUrl(workerUrl)

interface LocationMapProps {
  latitude: number
  longitude: number
  styleUrl: string
}

function createMarker(): HTMLElement {
  const element = document.createElement('div')
  element.setAttribute('role', 'img')
  element.setAttribute('aria-label', 'Dernière position connue de la voiture')
  element.className =
    'size-6 rounded-full border-4 border-bg bg-text shadow-[0_0_0_10px_rgb(221_226_230/0.18),0_0_40px_12px_rgb(221_226_230/0.25)]'
  return element
}

export default function LocationMap({ latitude, longitude, styleUrl }: LocationMapProps) {
  const container = useRef<HTMLDivElement>(null)
  const map = useRef<MapLibre | null>(null)
  const marker = useRef<Marker | null>(null)
  const [failed, setFailed] = useState(false)
  const start = useRef<[number, number]>([longitude, latitude])

  useEffect(() => {
    if (!container.current) return
    setFailed(false)
    let instance: MapLibre
    try {
      instance = new MapLibre({
        container: container.current,
        style: styleUrl,
        center: start.current,
        zoom: 15,
        attributionControl: false,
      })
    } catch {
      // WebGL indisponible.
      setFailed(true)
      return
    }
    instance.addControl(new AttributionControl({ compact: true }))
    instance.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    instance.on('error', () => {
      if (!instance.isStyleLoaded()) setFailed(true)
    })
    instance.on('load', () => setFailed(false))
    marker.current = new Marker({ element: createMarker() })
      .setLngLat(start.current)
      .addTo(instance)
    map.current = instance
    return () => {
      instance.remove()
      map.current = null
    }
  }, [styleUrl])

  useEffect(() => {
    start.current = [longitude, latitude]
    marker.current?.setLngLat([longitude, latitude])
    map.current?.easeTo({ center: [longitude, latitude] })
  }, [latitude, longitude])

  return (
    <div className="relative h-full bg-surface">
      <div ref={container} className="size-full" />
      {failed && (
        <p
          role="alert"
          className="absolute inset-0 grid place-items-center bg-surface px-8 text-center text-muted"
        >
          Le fond de carte ne s'affiche pas. La position reste disponible ci-dessous.
        </p>
      )}
    </div>
  )
}
